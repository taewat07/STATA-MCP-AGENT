const byId = (id) => document.getElementById(id);
const headers = () => ({Authorization: `Bearer ${byId('token').value}`, 'Content-Type': 'application/json'});
let selected = '';
async function api(path, init = {}) {
  const response = await fetch(path, {...init, headers: headers()});
  const type = response.headers.get('content-type') || '';
  const body = type.includes('json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(body.error?.message || body.error?.code || `HTTP ${response.status}`);
  return body;
}
function show(id, value) { byId(id).textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2); }
async function loadRuns() {
  try { const body = await api('/api/runs'); byId('runs').replaceChildren(...body.runs.map(run => {
    const row = document.createElement('tr');
    [run.created_at, run.run_name, run.status, `${run.actor_type}/${run.actor_client}`, run.run_id].forEach(value => {
      const cell = document.createElement('td'); cell.textContent = value; row.appendChild(cell);
    }); row.onclick = () => { selected = run.run_id; byId('selected').textContent = `${run.run_name} — ${run.run_id}`; }; return row;
  })); } catch (error) { byId('message').textContent = error.message; }
}
byId('load').onclick = loadRuns;
byId('prepare').onclick = async () => {
  try { const body = await api('/api/runs', {method: 'POST', body: JSON.stringify({run_name: byId('name').value, intent: byId('intent').value, dofile_content: byId('code').value})});
    byId('message').textContent = `Prepared ${body.run.run_id}`; await loadRuns(); } catch (error) { byId('message').textContent = error.message; }
};
function requireRun() { if (!selected) throw new Error('Select run first'); return selected; }
byId('files').onclick = async () => { try { const body = await api(`/api/runs/${requireRun()}/files`); show('detail', body); } catch (error) { show('detail', error.message); } };
byId('log').onclick = async () => { try { show('detail', await api(`/api/runs/${requireRun()}/log`)); } catch (error) { show('detail', error.message); } };
byId('results').onclick = async () => { try { show('detail', await api(`/api/runs/${requireRun()}/results`)); } catch (error) { show('detail', error.message); } };
byId('graphs').onclick = async () => { try { const body = await api(`/api/runs/${requireRun()}/graphs`); show('detail', body); byId('images').replaceChildren(...await Promise.all(body.data.graphs.map(async graph => { const item = await api(`/api/runs/${selected}/graphs?path=${encodeURIComponent(graph.relative_path)}`); const image = document.createElement('img'); image.alt = graph.relative_path; image.src = `data:${item.data.media_type};base64,${item.data.content}`; return image; }))); } catch (error) { show('detail', error.message); } };
byId('cancel').onclick = async () => { try { show('detail', await api(`/api/runs/${requireRun()}/cancel`, {method: 'POST'})); await loadRuns(); } catch (error) { show('detail', error.message); } };
byId('preview').onclick = async () => { try { show('data', await api('/api/data/preview', {method: 'POST', body: JSON.stringify({data_path: byId('dataPath').value, preview_rows: Number(byId('rows').value)})})); } catch (error) { show('data', error.message); } };
byId('compare').onclick = async () => { try { show('comparison', await api(`/api/runs/compare?left=${encodeURIComponent(byId('left').value)}&right=${encodeURIComponent(byId('right').value)}`)); } catch (error) { show('comparison', error.message); } };
