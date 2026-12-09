const $ = (id) => document.getElementById(id);
const state = { panel: 'rankings', pairs: [], pairOptions: [], version: 0, activity: [], ready: false };
const escapeHTML = (v) => String(v ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const finish = (v) => v == null ? 'Unclassified' : `P${v}`;
function message(text = '', error = false) { $('message').textContent = text; $('message').classList.toggle('error', error); }
async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed.');
  return data;
}
const columns = {
  'ranking-table': ['Rank', 'Driver', 'Starts', 'Wins', 'Points'],
  'comparison': ['Team', 'Driver', 'Races ahead', 'Shared races', 'Both unclassified', 'Tied finishes'],
  'shared-races': ['Race', 'Date', 'First driver finish', 'Second driver finish', 'Points (first / second)'],
  'circuit-table': ['Circuit', 'Country', 'Best finish', 'Race', 'Date', 'Points'],
  'summary-content': ['Season', 'Driver', 'Starts', 'Points', 'Wins', 'Category'],
  'sponsor-table': ['ID', 'Sponsor', 'Industry', 'Actions'],
};
function table(target, headings, rows, emptyText = 'No results for this selection.') {
  const body = rows.length
    ? rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')
    : `<tr><td class="empty-cell" colspan="${headings.length}">${escapeHTML(emptyText)}</td></tr>`;
  $(target).innerHTML = `<div class="table-wrap"><table><thead><tr>${headings.map(h => `<th scope="col">${escapeHTML(h)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
}
async function sharedRaces(version) {
  const selected = state.pairOptions.filter(p => String(p.season_year) === $('teammates-season').value)[Number($('pair').value)];
  const pair = state.pairs.find(p => p.first_id === selected?.first_id && p.second_id === selected?.second_id && p.team_id === selected?.team_id);
  if (!pair) {
    table('comparison', columns.comparison, []);
    table('shared-races', columns['shared-races'], []);
    return;
  }
  const data = await api(`/api/shared-races?season=${$('teammates-season').value}&first=${pair.first_id}&second=${pair.second_id}&team=${pair.team_id}`);
  if (version !== state.version) return;
  table('comparison', columns.comparison, [
    [escapeHTML(pair.team_name), escapeHTML(pair.first_driver), pair.first_ahead, pair.shared_races, pair.both_retired, pair.ties],
    [escapeHTML(pair.team_name), escapeHTML(pair.second_driver), pair.second_ahead, pair.shared_races, pair.both_retired, pair.ties],
  ]);
  table('shared-races', ['Race', 'Date', pair.first_driver, pair.second_driver, 'Points (first / second)'], data.map(r => [escapeHTML(r.race_name), escapeHTML(r.race_date), finish(r.first_finish), finish(r.second_finish), `${r.first_points} / ${r.second_points}`]));
}
async function render() {
  const version = ++state.version;
  const panel = state.panel;
  message('Loading database results…');
  try {
    const season = $(`${panel}-season`)?.value;
    if (panel === 'rankings') {
      const data = await api(`/api/rankings?season=${season}`);
      if (version !== state.version) return;
      table('ranking-table', ['Rank', 'Driver', 'Starts', 'Wins', 'Points'], data.map(r => [escapeHTML(r.rank), escapeHTML(r.driver), r.starts, r.wins, r.points]));
    } else if (panel === 'teammates') {
      const data = await api(`/api/teammates?season=${season}`);
      if (version !== state.version) return;
      state.pairs = data;
      await sharedRaces(version);
    } else if (panel === 'circuits') {
      const data = await api(`/api/circuits?driver=${$('circuit-driver').value}`);
      if (version !== state.version) return;
      table('circuit-table', ['Circuit', 'Country', 'Best finish', 'Race', 'Date', 'Points'], data.map(r => [escapeHTML(r.circuit_name), escapeHTML(r.country), finish(r.best_finish), escapeHTML(r.race_name), escapeHTML(r.race_date), r.points]));
    } else if (panel === 'summary') {
      const data = await api(`/api/summary?driver=${$('summary-driver').value}&season=${season}`);
      if (version !== state.version) return;
      table('summary-content', columns['summary-content'], data.map(r => [
        r.season_year, escapeHTML(`${r.first_name} ${r.last_name}`), r.recorded_starts,
        r.total_points, r.wins, escapeHTML(r.category),
      ]));
    } else if (panel === 'sponsors') {
      const data = await api('/api/sponsors');
      if (version !== state.version) return;
      table('sponsor-table', columns['sponsor-table'], data.map(r => [r.sponsor_id, escapeHTML(r.sponsor_name), escapeHTML(r.industry), r.is_demo ? `<div class="sponsor-edit"><input aria-label="New industry for ${escapeHTML(r.sponsor_name)}" id="industry-${r.sponsor_id}" maxlength="50" value="${escapeHTML(r.industry)}"><button data-update="${r.sponsor_id}">Update industry</button><button class="delete" data-delete="${r.sponsor_id}">Delete</button></div>` : '<span class="tag">Read-only</span>']));
    }
    if (version === state.version) message();
  } catch (error) { if (version === state.version) message(error.message, true); }
}
document.querySelectorAll('nav button').forEach(button => button.addEventListener('click', () => {
  state.panel = button.dataset.panel;
  document.querySelectorAll('nav button').forEach(b => { b.classList.toggle('active', b === button); b.setAttribute('aria-pressed', String(b === button)); });
  document.querySelectorAll('.panel').forEach(p => { p.hidden = p.id !== state.panel; });
  if (state.ready) render();
}));
function populatePairs() {
  const pairs = state.pairOptions.filter(p => String(p.season_year) === $('teammates-season').value);
  $('pair').innerHTML = pairs.length ? pairs.map((p, i) => `<option value="${i}">${escapeHTML(p.team_name)} · ${escapeHTML(p.first_driver)} / ${escapeHTML(p.second_driver)}</option>`).join('') : '<option>No teammate pairs in this season</option>';
  $('pair').disabled = !pairs.length;
}
document.querySelectorAll('.season-filter').forEach(select => select.addEventListener('change', () => {
  if (select.id === 'teammates-season') populatePairs();
  if (state.ready) render();
}));
['circuit-driver', 'summary-driver', 'pair'].forEach(id => $(id).addEventListener('change', () => {
  if (state.ready) render();
}));
async function changeSponsor(method, path, body, button) {
  button.disabled = true;
  try {
    const result = await api(path, { method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
    state.activity.unshift(`${result.message} ${result.changes} row affected.`);
    $('activity').innerHTML = state.activity.map(s => `<li>${escapeHTML(s)}</li>`).join('');
    await render();
    message(result.message);
  } catch (error) { message(error.message, true); }
  finally { button.disabled = false; }
}
$('add-sponsor').addEventListener('submit', e => {
  e.preventDefault();
  changeSponsor('POST', '/api/sponsors', Object.fromEntries(new FormData(e.target)), e.submitter);
});
$('sponsor-table').addEventListener('click', e => {
  const update = e.target.dataset.update, remove = e.target.dataset.delete;
  if (update) changeSponsor('PATCH', `/api/sponsors/${update}`, {industry: $(`industry-${update}`).value}, e.target);
  if (remove) changeSponsor('DELETE', `/api/sponsors/${remove}`, {}, e.target);
});
async function initialize() {
  try {
    const data = await api('/api/options');
    document.querySelectorAll('.season-filter').forEach(select => {
      select.innerHTML = data.seasons.map(s => `<option value="${s.season_year}">${s.season_year} (${s.races} races)</option>`).join('');
      select.value = String(data.seasons.find(s => s.races > 0)?.season_year || data.seasons[0]?.season_year || '');
      select.disabled = !data.seasons.length;
    });
    document.querySelectorAll('.driver').forEach(select => {
      select.innerHTML = data.drivers.map(d => `<option value="${d.driver_id}">${escapeHTML(d.name)}</option>`).join('');
      if (data.drivers.some(d => d.driver_id === 1)) select.value = '1';
      select.disabled = !data.drivers.length;
    });
    state.pairOptions = data.pairs;
    populatePairs();
    state.ready = true;
    await render();
  } catch (e) { message(`Could not load the database: ${e.message} Refresh to retry.`, true); }
}
Object.entries(columns).forEach(([id, headings]) => table(id, headings, [], 'Loading data…'));
initialize();
