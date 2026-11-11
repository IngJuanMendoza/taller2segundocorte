-- Catalogo de tipos de documento medico
INSERT INTO tipos_documento (codigo, nombre, descripcion) VALUES
  ('HC',   'Historia clinica',          'Registro de atencion / evolucion del paciente'),
  ('LAB',  'Resultado de laboratorio',  'Examenes clinicos de laboratorio'),
  ('IMG',  'Imagen diagnostica',        'Rayos X, ecografias, TAC, RM e informes'),
  ('FORM', 'Formula medica',            'Prescripcion de medicamentos'),
  ('INC',  'Incapacidad medica',        'Certificado de incapacidad'),
  ('CONS', 'Consentimiento informado',  'Consentimiento firmado por el paciente'),
  ('EPI',  'Epicrisis',                 'Resumen de egreso hospitalario');

-- Ubicaciones logicas: 2 copias operativas (activo-activo) + 1 backup independiente
INSERT INTO ubicaciones_almacenamiento
  (codigo, rol, endpoint_url, bucket, perfil_credenciales, prioridad_lectura, descripcion) VALUES
  ('PRIMARIA',   'OPERATIVA', 'http://s3-primaria:4566',   'pepicloud-docs-primaria',     'primaria',   1,
   'Nodo de almacenamiento A - copia operativa (activo)'),
  ('SECUNDARIA', 'OPERATIVA', 'http://s3-secundaria:4566', 'pepicloud-docs-secundaria',   'secundaria', 2,
   'Nodo de almacenamiento B - copia operativa (activo)'),
  ('BACKUP',     'BACKUP',    'http://s3-backup:4566',     'pepicloud-backup-documental', 'backup',     3,
   'Nodo de backup documental independiente (no es copia activa)');
