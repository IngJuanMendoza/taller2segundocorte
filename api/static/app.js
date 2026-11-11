// Utilidades comunes de la interfaz PepiCloud
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function toast(msg, tipo = "") {
  const box = $("#toast");
  const d = document.createElement("div");
  d.className = "t " + tipo;
  d.textContent = msg;
  box.appendChild(d);
  setTimeout(() => d.remove(), 6500);
}

function tokenAdmin() {
  const el = $("#admin-token");
  return el ? el.value.trim() : "";
}

async function api(url, opts = {}) {
  opts.headers = Object.assign({}, opts.headers || {});
  const t = tokenAdmin();
  if (t) opts.headers["X-Admin-Token"] = t;
  const r = await fetch(url, opts);
  let cuerpo = null;
  const ct = r.headers.get("content-type") || "";
  if (ct.includes("application/json")) cuerpo = await r.json();
  if (!r.ok) {
    const msg = cuerpo?.error || cuerpo?.detail?.[0]?.msg || cuerpo?.detail || r.statusText;
    const e = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    e.status = r.status; e.cuerpo = cuerpo;
    throw e;
  }
  return cuerpo ?? r;
}

function fecha(v) { return v ? new Date(v).toLocaleString("es-CO") : "—"; }
function bytes(n) { if (n < 1024) return n + " B"; if (n < 1048576) return (n / 1024).toFixed(1) + " KB"; return (n / 1048576).toFixed(2) + " MB"; }

function encabezado(activo) {
  document.body.insertAdjacentHTML("afterbegin", `
    <header class="top">
      <div class="logo">Pepi<span>Cloud</span></div>
      <nav>
        <a href="/index.html" class="${activo === "inicio" ? "activo" : ""}">Estado del sistema</a>
        <a href="/pacientes.html" class="${activo === "pacientes" ? "activo" : ""}">Pacientes</a>
        <a href="/documentos.html" class="${activo === "documentos" ? "activo" : ""}">Documentos</a>
      </nav>
      <div class="admin">Token admin <input id="admin-token" type="password" placeholder="(para eliminar)" autocomplete="off"></div>
    </header>
    <div class="estado-bar" id="estado-bar"><span class="nodo">Consultando estado…</span></div>
    <div id="toast"></div>`);
  try { $("#admin-token").value = sessionStorage.getItem("pepi-admin") || ""; } catch (_) {}
  $("#admin-token").addEventListener("change", (e) => { try { sessionStorage.setItem("pepi-admin", e.target.value); } catch (_) {} });
  refrescarEstado();
  setInterval(refrescarEstado, 5000);
}

let ultimoEstado = null;
async function refrescarEstado() {
  const bar = $("#estado-bar");
  try {
    const s = await (await fetch("/api/salud")).json();
    ultimoEstado = s;
    const nodo = (nombre, arriba, extra = "") =>
      `<span class="nodo ${arriba ? "arriba" : "abajo"}"><i></i>${esc(nombre)} ${extra}</span>`;
    let h = nodo("API", true) + nodo("PostgreSQL", s.base_datos === "ARRIBA") + nodo("KMS", s.kms === "ARRIBA");
    for (const u of s.almacenamiento || []) {
      h += nodo(`S3 ${u.codigo}`, u.estado === "ARRIBA", u.estado !== "ARRIBA" ? `(${u.estado})` : "");
    }
    bar.innerHTML = h;
    document.dispatchEvent(new CustomEvent("estado", { detail: s }));
  } catch (e) {
    bar.innerHTML = `<span class="nodo abajo"><i></i>API no responde</span>`;
  }
}

function badgeCopia(c) {
  const cls = { DISPONIBLE: "b-ok", PENDIENTE: "b-warn", FALTANTE: "b-bad", NO_DISPONIBLE: "b-bad", ERROR: "b-bad", ELIMINADA: "b-gris" }[c.estado] || "b-gris";
  const etiqueta = c.rol === "BACKUP" ? "BACKUP" : c.ubicacion;
  return `<span class="badge ${cls}" title="${esc(c.bucket)} · v=${esc(c.version_id || "-")}\n${esc(c.detalle || "")}">${esc(etiqueta)}: ${esc(c.estado)}</span>`;
}
