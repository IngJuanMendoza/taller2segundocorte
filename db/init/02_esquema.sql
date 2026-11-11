-- =============================================================================
--  PepiCloud - Esquema de base de datos (PostgreSQL 17)
--  Solo metadatos y referencias: los archivos NO se guardan como BLOB aqui,
--  viven cifrados en el almacenamiento de objetos (LocalStack S3).
-- =============================================================================

-- ----------------------------------------------------------------- PERSONAS
CREATE TABLE personas (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tipo_identificacion   varchar(3)   NOT NULL
                          CHECK (tipo_identificacion IN ('CC','TI','CE','PA','RC')),
    numero_identificacion varchar(20)  NOT NULL,
    nombres               varchar(100) NOT NULL,
    apellidos             varchar(100) NOT NULL,
    fecha_nacimiento      date,
    sexo                  char(1) CHECK (sexo IN ('F','M','I')),
    telefono              varchar(20),
    correo                varchar(120),
    creado_en             timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT uq_persona_identificacion UNIQUE (tipo_identificacion, numero_identificacion)
);
COMMENT ON TABLE personas IS 'Pacientes. Se identifican de forma unica por id (UUID) y por tipo+numero de identificacion';

-- -------------------------------------------------------- TIPOS DE DOCUMENTO
CREATE TABLE tipos_documento (
    id          smallserial PRIMARY KEY,
    codigo      varchar(10)  NOT NULL UNIQUE,
    nombre      varchar(80)  NOT NULL,
    descripcion varchar(250)
);

-- ------------------------------------------- UBICACIONES LOGICAS DE ALMACENAMIENTO
-- Cada fila es un nodo de almacenamiento de objetos (endpoint + bucket).
-- La aplicacion NO tiene rutas quemadas: lee de aqui donde estan las copias.
CREATE TABLE ubicaciones_almacenamiento (
    id                  smallserial PRIMARY KEY,
    codigo              varchar(20)  NOT NULL UNIQUE,
    rol                 varchar(10)  NOT NULL CHECK (rol IN ('OPERATIVA','BACKUP')),
    endpoint_url        varchar(200) NOT NULL,
    bucket              varchar(63)  NOT NULL,
    region              varchar(30)  NOT NULL DEFAULT 'us-east-1',
    perfil_credenciales varchar(40)  NOT NULL,
    prioridad_lectura   smallint     NOT NULL,
    activa              boolean      NOT NULL DEFAULT true,
    descripcion         varchar(250)
);

-- --------------------------------------------------------------- DOCUMENTOS
CREATE TABLE documentos (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    persona_id          uuid         NOT NULL REFERENCES personas(id) ON DELETE RESTRICT,
    tipo_documento_id   smallint     NOT NULL REFERENCES tipos_documento(id),
    titulo              varchar(200) NOT NULL,
    descripcion         text,
    fecha_documento     date,
    nombre_archivo      varchar(255) NOT NULL,
    tipo_contenido      varchar(120) NOT NULL,
    tamano_bytes        bigint       NOT NULL,
    sha256_original     char(64)     NOT NULL,           -- integridad del archivo original
    clave_objeto        varchar(400) NOT NULL UNIQUE,    -- pacientes/<persona>/<tipo>/<documento>.enc
    algoritmo_cifrado   varchar(30)  NOT NULL DEFAULT 'AES-256-GCM',
    kms_key_id          varchar(200) NOT NULL,
    clave_datos_cifrada bytea        NOT NULL,           -- data key envuelta por KMS (~150 bytes, no es el archivo)
    retener_hasta       timestamptz  NOT NULL,           -- fin del periodo de inmutabilidad
    estado              varchar(15)  NOT NULL DEFAULT 'ACTIVO' CHECK (estado IN ('ACTIVO','ELIMINADO')),
    creado_en           timestamptz  NOT NULL DEFAULT now(),
    eliminado_en        timestamptz,
    eliminado_por       varchar(60)
);
CREATE INDEX ix_documentos_persona ON documentos(persona_id);

-- ------------------------------------------------------- COPIAS DE CADA DOCUMENTO
-- Relaciona cada documento con sus 2 copias operativas y su backup.
CREATE TABLE copias_documento (
    id              bigserial PRIMARY KEY,
    documento_id    uuid        NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    ubicacion_id    smallint    NOT NULL REFERENCES ubicaciones_almacenamiento(id),
    clave_objeto    varchar(400) NOT NULL,
    version_id      varchar(200),
    etag            varchar(100),
    sha256_cifrado  char(64),
    estado          varchar(15) NOT NULL DEFAULT 'PENDIENTE'
                    CHECK (estado IN ('PENDIENTE','DISPONIBLE','FALTANTE','NO_DISPONIBLE','ELIMINADA','ERROR')),
    almacenado_en   timestamptz,
    verificado_en   timestamptz,
    detalle         text,
    CONSTRAINT uq_copia UNIQUE (documento_id, ubicacion_id)
);
CREATE INDEX ix_copias_estado ON copias_documento(estado);

-- ---------------------------------------------------------------- AUDITORIA
CREATE TABLE auditoria (
    id           bigserial PRIMARY KEY,
    ocurrido_en  timestamptz NOT NULL DEFAULT now(),
    accion       varchar(40) NOT NULL,
    resultado    varchar(10) NOT NULL CHECK (resultado IN ('OK','RECHAZADO','ERROR')),
    actor        varchar(60),
    documento_id uuid,
    persona_id   uuid,
    detalle      jsonb
);
CREATE INDEX ix_auditoria_fecha ON auditoria(ocurrido_en DESC);

-- =============================================================================
--  INMUTABILIDAD EN LA BASE DE DATOS
--  Ademas del Object Lock del almacenamiento, un trigger impide modificar los
--  metadatos de un documento y bloquea su eliminacion antes de retener_hasta.
--  Aplica a cualquier usuario (incluido el admin de la aplicacion).
-- =============================================================================
CREATE OR REPLACE FUNCTION fn_documentos_inmutables() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF now() < OLD.retener_hasta THEN
            RAISE EXCEPTION 'PEPI-RETENCION: el documento % esta protegido hasta %', OLD.id, OLD.retener_hasta;
        END IF;
        RETURN OLD;
    END IF;

    -- UPDATE: el contenido y los metadatos son inmutables
    IF (NEW.id, NEW.persona_id, NEW.tipo_documento_id, NEW.titulo, NEW.descripcion,
        NEW.fecha_documento, NEW.nombre_archivo, NEW.tipo_contenido, NEW.tamano_bytes,
        NEW.sha256_original, NEW.clave_objeto, NEW.algoritmo_cifrado, NEW.kms_key_id,
        NEW.clave_datos_cifrada, NEW.retener_hasta, NEW.creado_en)
       IS DISTINCT FROM
       (OLD.id, OLD.persona_id, OLD.tipo_documento_id, OLD.titulo, OLD.descripcion,
        OLD.fecha_documento, OLD.nombre_archivo, OLD.tipo_contenido, OLD.tamano_bytes,
        OLD.sha256_original, OLD.clave_objeto, OLD.algoritmo_cifrado, OLD.kms_key_id,
        OLD.clave_datos_cifrada, OLD.retener_hasta, OLD.creado_en) THEN
        RAISE EXCEPTION 'PEPI-INMUTABLE: el documento % no puede modificarse', OLD.id;
    END IF;

    IF NEW.estado = 'ELIMINADO' AND OLD.estado <> 'ELIMINADO' AND now() < OLD.retener_hasta THEN
        RAISE EXCEPTION 'PEPI-RETENCION: el documento % esta protegido hasta %', OLD.id, OLD.retener_hasta;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_documentos_inmutables
    BEFORE UPDATE OR DELETE ON documentos
    FOR EACH ROW EXECUTE FUNCTION fn_documentos_inmutables();

-- ------------------------------------------------------------------ PERMISOS
GRANT USAGE ON SCHEMA public TO pepicloud_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pepicloud_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO pepicloud_app;
REVOKE UPDATE, DELETE ON auditoria FROM pepicloud_app;   -- la auditoria es solo insercion
