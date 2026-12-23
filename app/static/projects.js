(() => {
  const panel = document.getElementById("liseth-pane-projects");
  const el = name => document.getElementById("work-" + name);
  const list = el("list"), result = el("result");
  let state = {}, observations = [], busy = false;
  const url = () => "/projects/" + encodeURIComponent(state.name);
  const lines = id => el(id).value.split("\n").map(s => s.trim()).filter(Boolean);

  async function request(path = "", method = "GET", value) {
    const res = await fetch("/api/suite/work" + path, {
      method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(value), cache:"no-store"
    });
    const data = await res.json();
    if (!res.ok) throw Error(Array.isArray(data.detail)
      ? data.detail.map(e => e.loc.slice(1).join(".") + " · " + e.msg).join("\n")
      : data.detail || data.error || "No se pudo completar la operación.");
    return data;
  }
  async function perform(fn) {
    if (busy) return;
    busy = panel.inert = true;
    result.textContent = "Consultando…";
    try { result.textContent = await fn() || ""; }
    catch (e) { result.textContent = e.message; }
    finally { busy = panel.inert = false; }
  }
  function bind(id, fn) {
    el(id).addEventListener("click", () => perform(fn));
  }
  function describe(run) {
    const status = {pending:"Pendiente", simulation:"Simulación", completed:"Completado",
      failed:"Falló", cancelled:"Cancelado", condition_not_met:"Condición sin cumplir"}[run.status];
    const desc = run.plan.map(s => s.id + " v" + s.version + " (" + s.agent + ")").join(" → ");
    const info = run.results?.scan;
    return [status + " · " + desc, run.error, info && (info.changed.length + " cambios · " +
      info.deleted.length + " eliminados · " + info.reused + " reutilizados · " + info.bytesRead + " bytes leídos"),
      run.results?.review?.blocked?.length && "Bloqueos · " + run.results.review.blocked.join(", ")].filter(Boolean).join("\n");
  }
  function approval(run) {
    const row = document.createElement("p");
    row.textContent = describe(run) + " · r" + run.spec.revision + " · " + run.spec.condition + " · " +
      new Date(run.availableAt).toLocaleString() + " ";
    for (const [action, label] of [["approve", "Aprobar"], ["cancel", "Cancelar"]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "liseth-tab-btn";
      button.textContent = label;
      button.onclick = () => perform(async () => {
        const done = await request(url() + "/runs/" + run.id + "/" + action, "POST");
        await load();
        return describe(done);
      });
      row.append(button);
    }
    return row;
  }
  async function load() {
    const name = list.value;
    const data = name ? await request("/projects/" + encodeURIComponent(name)) : {};
    state = data.project || {};
    el("name").value = name;
    el("name").readOnly = !!name;
    el("state").value = state.status || "active";
    el("goals").value = (state.goals || []).join("\n");
    el("root").value = state.root || "";
    el("tasks").value = (state.tasks || []).map(t => (t.status === "done" ? "[x] " : "") + t.title).join("\n");
    el("use").disabled = !name || state.status !== "active";
    el("flow").disabled = !name;
    el("overview").textContent = name ? "Revisión " + state.revision + " · " + data.report.files +
      " archivos · " + data.report.invalid.length + " con errores\nSiguiente paso · " +
      (data.report.nextActions.join(" · ") || "Sin tareas disponibles") : "Guarda un proyecto para preparar un flujo.";
    el("pending").replaceChildren(...(data.pending || []).map(approval));
    el("history").textContent = [...(data.runs || []).map(describe), ...(data.history || []).slice(0,5)
      .map(e => new Date(e.at).toLocaleString() + " · " + e.action), ...observations.slice(0,5)
      .map(o => o.provider + " · " + o.intent + " · " + o.latencyMs + " ms")].join("\n");
  }
  async function refresh(name) {
    const data = await request();
    observations = data.observations;
    list.replaceChildren(new Option("Nuevo proyecto", ""), ...data.projects.map(p => new Option(p.name, p.name)));
    list.value = name || "";
    const steps = data.skills.filter(s => s.enabled).sort((a,b) => ["scan","review","report"].indexOf(a.operation)
      - ["scan","review","report"].indexOf(b.operation));
    el("steps").replaceChildren(...steps.map(s => {
      const label = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.value = s.id;
      check.checked = s.builtin && s.id !== "scan";
      label.append(check, " " + s.description + " · " + s.permissions.join(", "));
      return label;
    }));
    await load();
  }
  list.onchange = () => perform(load);
  for (const id of ["name","root","goals","tasks","state"]) {
    el(id).addEventListener("input", () => {
      el("flow").disabled = el("use").disabled = true;
      result.textContent = "Guarda los cambios antes de continuar.";
    });
  }
  bind("save", async () => {
    const tasks = lines("tasks").map(line => {
      const title = line.replace(/^\[x\]\s+/i, "");
      const prev = state.tasks?.find(t => t.title === title);
      return {...prev, title, status: line !== title ? "done" : prev?.status === "blocked" ? "blocked" : "open"};
    });
    const saved = await request("/projects", "PUT", {
      name:el("name").value, status:el("state").value, goals:lines("goals"), tasks,
      revision:state.revision || 0, root:el("root").value.trim() || null, description:state.description,
      decisions:state.decisions, issues:state.issues
    });
    await refresh(saved.name);
    return "Proyecto guardado.";
  });
  bind("use", () => {
    const input = document.getElementById("memory-project");
    input.value = state.name;
    input.dispatchEvent(new Event("change"));
    return input.value === state.name ? "Chat activo · " + state.name : "Espera a que termine el turno.";
  });
  async function plan(simulate) {
    const steps = [...el("steps").querySelectorAll("input:checked")].map(c => c.value);
    const run = await request(url()+"/runs","POST",{
      steps, revision:state.revision, condition:el("condition").value, simulate, approval:true
    });
    await load();
    return describe(run);
  }
  bind("simulate", () => plan(true));
  bind("prepare", () => plan(false));
  bind("eval", async () => {
    const report = await request("/evaluations","POST");
    return report.suite + " · " + report.agents.length + " perfiles · " + report.failed + " fallos";
  });
  window.loadProjectPanel = () => {
    if (!el("steps").children.length) perform(() => refresh(localStorage.getItem("liseth_memory_project")));
  };
})();
