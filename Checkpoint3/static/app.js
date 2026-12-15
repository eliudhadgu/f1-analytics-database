const $ = (id) => document.getElementById(id);
const state = { panel: 'rankings', pairs: [], pairOptions: [], version: 0, activity: [], raceSeason: null, adminMode: 'results', seasonYears: [], teamList: [], circuitList: [], circuitMode: 'driver', rankingMode: 'standings', rankRaceSeason: null, ready: false };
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
  'sponsor-table': ['ID', 'Sponsor', 'Industry', 'Teams', 'Actions'],
  'admin-driver-table': ['ID', 'First name', 'Last name', 'Nationality', 'Date of birth', 'Actions'],
  'admin-team-table': ['ID', 'Team', 'Home country', 'Actions'],
  'admin-race-table': ['ID', 'Race', 'Season', 'Round', 'Date', 'Circuit', 'Actions'],
  'race-table': ['Pos', 'Driver', 'Team', 'Grid', 'Places', 'Points', 'Status'],
  'circuit-drivers-table': ['Driver', 'Starts', 'Wins', 'Podiums', 'Best finish', 'Points'],
  'team-seasons': ['Season', 'Races', 'Points', 'Points per race', 'Wins', 'Podiums', 'Engine supplier'],
  'team-drivers': ['Driver', 'Car number', 'From', 'Until'],
  'team-sponsors': ['Sponsor', 'Industry', 'From', 'Until'],
  'results-table': ['Driver', 'Team', 'Grid', 'Finish', 'Points', 'Status', 'Actions'],
};
function table(target, headings, rows, emptyText = 'No results for this selection.') {
  const body = rows.length
    ? rows.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join('')}</tr>`).join('')
    : `<tr><td class="empty-cell" colspan="${headings.length}">${escapeHTML(emptyText)}</td></tr>`;
  $(target).innerHTML = `<div class="table-wrap"><table><thead><tr>${headings.map(h => `<th scope="col">${escapeHTML(h)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
}
const until = (v) => v ?? 'Present';
async function renderTeam(version) {
  const data = await api(`/api/team-profile?team=${$('team-select').value}`);
  if (version !== state.version) return;
  const sum = (key) => data.seasons.reduce((total, s) => total + s[key], 0);
  $('team-stats').innerHTML = [
    [data.seasons.length, 'Seasons in the data'], [sum('wins'), 'Race wins'],
    [sum('podiums'), 'Podium finishes'], [sum('points'), 'Points scored'],
  ].map(([value, label]) => `<div class="stat"><strong>${escapeHTML(value)}</strong><span>${label}</span></div>`).join('');
  table('team-seasons', columns['team-seasons'], data.seasons.map((s, i) => {
    const switched = i > 0 && s.engine !== data.seasons[i - 1].engine;
    return [s.season_year, s.races, s.points, (s.points / s.races).toFixed(1), s.wins, s.podiums,
      escapeHTML(s.engine) + (switched ? ' <span class="pill">Engine switch</span>' : '')];
  }), 'This team has no results in the database.');
  table('team-drivers', columns['team-drivers'], data.drivers.map(d => [escapeHTML(d.driver), escapeHTML(d.car_number), escapeHTML(d.start_date), until(d.end_date)]), 'No drivers recorded.');
  table('team-sponsors', columns['team-sponsors'], data.sponsors.map(s => [escapeHTML(s.sponsor_name), escapeHTML(s.industry), escapeHTML(s.start_date), until(s.end_date)]), 'No sponsors recorded for this team.');
}
const STATUSES = ['Finished', 'Retired', 'Disqualified', 'Not classified', 'Did not start'];
async function loadRaces(season, selectId = 'results-race', stateKey = 'raceSeason') {
  const races = await api(`/api/races?season=${season}`);
  const select = $(selectId), previous = select.value;
  select.innerHTML = races.length
    ? races.map(r => `<option value="${r.race_id}">Round ${r.round_number} · ${escapeHTML(r.race_name)} (${escapeHTML(r.race_date)})</option>`).join('')
    : '<option>No races in this season</option>';
  if ([...select.options].some(o => o.value === previous)) select.value = previous;
  select.disabled = !races.length;
  state[stateKey] = season;
}
// Places gained (+) or lost (-) between grid slot and finish; blank if either is unknown.
function places(grid, finishPosition) {
  if (grid == null || finishPosition == null) return '—';
  const change = grid - finishPosition;
  return change > 0 ? `+${change}` : change < 0 ? `−${-change}` : '0';
}
function raceRow(r) {
  return [escapeHTML(r.finish_position), escapeHTML(r.driver) + (r.modified ? ' <span class="pill">Corrected</span>' : ''),
    escapeHTML(r.team_name), escapeHTML(r.grid_position), places(r.grid_position, r.finish_position), r.points, escapeHTML(r.status)];
}
function resultRow(r) {
  const id = `${r.race_id}-${r.driver_id}`, who = escapeHTML(r.driver);
  const statuses = STATUSES.map(s => `<option${s === r.status ? ' selected' : ''}>${s}</option>`).join('');
  return [
    who + (r.modified ? ' <span class="pill">Corrected</span>' : ''),
    escapeHTML(r.team_name), escapeHTML(r.grid_position),
    `<input type="number" id="finish-${id}" aria-label="Finish position for ${who}" min="1" step="1" value="${r.finish_position ?? ''}"${r.status === 'Finished' ? '' : ' disabled'}>`,
    `<input type="number" id="points-${id}" aria-label="Points for ${who}" min="0" max="60" step="0.5" value="${r.points}">`,
    `<select id="status-${id}" aria-label="Status for ${who}">${statuses}</select>`,
    `<div class="sponsor-edit"><button data-save="${id}">Save</button>${r.modified ? `<button class="delete" data-restore="${id}">Restore original</button>` : ''}</div>`,
  ];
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
    if (panel === 'rankings' && state.rankingMode === 'race') {
      if (state.rankRaceSeason !== season) {
        await loadRaces(season, 'rankings-race', 'rankRaceSeason');
        if (version !== state.version) return;
      }
      const race = $('rankings-race').disabled ? '' : $('rankings-race').value;
      const data = race ? await api(`/api/race-results?race=${race}`) : [];
      if (version !== state.version) return;
      table('race-table', columns['race-table'], data.map(raceRow), 'No race results for this selection.');
    } else if (panel === 'rankings') {
      const data = await api(`/api/rankings?season=${season}`);
      if (version !== state.version) return;
      table('ranking-table', ['Rank', 'Driver', 'Starts', 'Wins', 'Points'], data.map(r => [escapeHTML(r.rank), escapeHTML(r.driver), r.starts, r.wins, r.points]));
    } else if (panel === 'teammates') {
      const data = await api(`/api/teammates?season=${season}`);
      if (version !== state.version) return;
      state.pairs = data;
      await sharedRaces(version);
    } else if (panel === 'circuits' && state.circuitMode === 'circuit') {
      const data = await api(`/api/circuit-drivers?circuit=${$('circuit-select').value}`);
      if (version !== state.version) return;
      table('circuit-drivers-table', columns['circuit-drivers-table'], data.map(r => [escapeHTML(r.driver), r.starts, r.wins, r.podiums, finish(r.best_finish), r.points]), 'No drivers have raced at this circuit.');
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
    } else if (panel === 'team') {
      await renderTeam(version);
    } else if (panel === 'admin') {
      await renderAdmin(version);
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
['circuit-driver', 'circuit-select', 'summary-driver', 'pair', 'rankings-race'].forEach(id => $(id).addEventListener('change', () => {
  if (state.ready) render();
}));

// ---- Admin: add / edit / delete for drivers, teams, races and sponsors ----
const val = (v) => v == null ? '' : escapeHTML(v);
const textBox = (name, v, label, max) => `<input data-field="${name}" aria-label="${label}" maxlength="${max}" value="${val(v)}">`;
const dateBox = (name, v, label) => `<input type="date" data-field="${name}" aria-label="${label}" value="${val(v)}">`;
const pick = (name, options, selected, label) => `<select data-field="${name}" aria-label="${label}">${options.map(([v, t]) =>
  `<option value="${escapeHTML(v)}"${String(v) === String(selected) ? ' selected' : ''}>${escapeHTML(t)}</option>`).join('')}</select>`;
const saveDelete = (id) => `<div class="sponsor-edit"><button data-admin-save="${id}">Save</button><button class="delete" data-admin-delete="${id}">Delete</button></div>`;
const teamChoices = () => [['', 'No team'], ...state.teamList.map(t => [t.team_id, t.team_name])];
const ADMIN = {
  drivers: { path: '/api/drivers', list: '/api/admin/drivers', table: 'admin-driver-table', form: 'add-driver', note: 'note-drivers', noun: 'driver',
    row: r => [r.driver_id, textBox('first_name', r.first_name, 'First name', 50), textBox('last_name', r.last_name, 'Last name', 50),
      textBox('nationality', r.nationality, 'Nationality', 50), dateBox('date_of_birth', r.date_of_birth, 'Date of birth'), saveDelete(r.driver_id)] },
  teams: { path: '/api/teams', list: '/api/admin/teams', table: 'admin-team-table', form: 'add-team', note: 'note-teams', noun: 'team',
    row: r => [r.team_id, textBox('team_name', r.team_name, 'Team name', 100), textBox('home_country', r.home_country, 'Home country', 50), saveDelete(r.team_id)] },
  races: { path: '/api/races', list: '/api/admin/races', table: 'admin-race-table', form: 'add-race', note: 'note-races', noun: 'race',
    row: r => [r.race_id, textBox('race_name', r.race_name, 'Race name', 100),
      pick('season_year', state.seasonYears.map(y => [y, y]), r.season_year, 'Season'),
      `<input type="number" data-field="round_number" aria-label="Round" min="1" max="30" step="1" value="${val(r.round_number)}">`,
      dateBox('race_date', r.race_date, 'Race date'),
      pick('circuit_id', state.circuitList.map(c => [c.circuit_id, c.circuit_name]), r.circuit_id, 'Circuit'), saveDelete(r.race_id)] },
  sponsors: { path: '/api/sponsors', list: '/api/sponsors', table: 'sponsor-table', form: 'add-sponsor', noun: 'sponsor',
    row: r => r.is_demo ? [r.sponsor_id, textBox('sponsor_name', r.sponsor_name, 'Sponsor name', 100), textBox('industry', r.industry, 'Industry', 50),
      `<div class="link-edit">${pick('team_id', teamChoices(), r.link_team_id ?? '', 'Team')}${dateBox('start_date', r.link_start, 'Sponsorship start')}${dateBox('end_date', r.link_end, 'Sponsorship end')}</div>`,
      saveDelete(r.sponsor_id)]
      : [r.sponsor_id, escapeHTML(r.sponsor_name), escapeHTML(r.industry), escapeHTML(r.teams), '<span class="pill">Read-only</span>'] },
};
async function renderAdmin(version) {
  if (state.adminMode === 'results') {
    const season = $('results-season').value;
    if (state.raceSeason !== season) {
      await loadRaces(season);
      if (version !== state.version) return;
    }
    const race = $('results-race').disabled ? '' : $('results-race').value;
    const data = race ? await api(`/api/race-results?race=${race}`) : [];
    if (version !== state.version) return;
    table('results-table', columns['results-table'], data.map(resultRow));
    return;
  }
  const spec = ADMIN[state.adminMode];
  const data = await api(spec.list);
  if (version !== state.version) return;
  const records = Array.isArray(data) ? data : data.records;
  table(spec.table, columns[spec.table], records.map(spec.row),
    `No ${state.adminMode} have been created here yet. Use the form above.`);
  if (spec.note) $(spec.note).textContent = `${data.imported} imported ${state.adminMode} are read-only. Only the ones below can be edited or deleted.`;
}
function setAdminMode(mode) {
  state.adminMode = mode;
  document.querySelectorAll('#admin .modes button').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === mode);
    b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
  });
  document.querySelectorAll('.admin-area').forEach(area => { area.hidden = area.id !== `admin-${mode}`; });
  if (state.ready && state.panel === 'admin') render();
}
document.querySelectorAll('#admin .modes button').forEach(b => b.addEventListener('click', () => setAdminMode(b.dataset.mode)));
async function adminChange(method, path, body, button, subject) {
  button.disabled = true;
  try {
    const result = await api(path, { method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
    state.activity.unshift(`${result.message} ${subject ? subject + '. ' : ''}${result.changes} row affected.`);
    $('activity').innerHTML = state.activity.map(s => `<li>${escapeHTML(s)}</li>`).join('');
    if (state.adminMode !== 'results') await refreshOptions();  // new/edited/deleted records feed the other tabs' dropdowns
    await render();
    message(result.message);
    return true;
  } catch (error) { message(error.message, true); return false; }
  finally { button.disabled = false; }
}
Object.entries(ADMIN).forEach(([mode, spec]) => {
  $(spec.form).addEventListener('submit', async e => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    if (await adminChange('POST', spec.path, body, e.submitter, body.sponsor_name || body.team_name || body.race_name || `${body.first_name ?? ''} ${body.last_name ?? ''}`.trim())) e.target.reset();
  });
  $(spec.table).addEventListener('click', e => {
    const save = e.target.dataset.adminSave, remove = e.target.dataset.adminDelete;
    if (!save && !remove) return;
    const row = e.target.closest('tr');
    const body = Object.fromEntries([...row.querySelectorAll('[data-field]')].map(el => [el.dataset.field, el.value]));
    const name = row.querySelector('[data-field]').value;
    if (save) adminChange('PATCH', `${spec.path}/${save}`, body, e.target, name);
    if (remove) adminChange('DELETE', `${spec.path}/${remove}`, {}, e.target, name);
  });
});
async function changeResult(method, path, body, button) {
  button.disabled = true;
  try {
    const driver = button.closest('tr').firstElementChild.firstChild.textContent.trim();
    const result = await api(path, { method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
    state.activity.unshift(`${result.message} ${driver}, ${$('results-race').selectedOptions[0].textContent}. ${result.changes} row affected.`);
    $('activity').innerHTML = state.activity.map(s => `<li>${escapeHTML(s)}</li>`).join('');
    await render();
    message(result.message);
  } catch (error) { message(error.message, true); }
  finally { button.disabled = false; }
}
$('team-select').addEventListener('change', () => { if (state.ready) render(); });
$('results-race').addEventListener('change', () => { if (state.ready) render(); });
$('results-table').addEventListener('change', e => {
  if (!e.target.id.startsWith('status-')) return;
  const finish = $('finish-' + e.target.id.slice('status-'.length));
  finish.disabled = e.target.value !== 'Finished';
  if (finish.disabled) finish.value = '';
});
$('results-table').addEventListener('click', e => {
  const save = e.target.dataset.save, restore = e.target.dataset.restore;
  if (save) {
    const [race, driver] = save.split('-');
    const finish = $(`finish-${save}`).value, points = $(`points-${save}`).value;
    changeResult('PATCH', `/api/results/${race}/${driver}`, {
      finish_position: finish === '' ? null : Number(finish),
      points: points === '' ? null : Number(points),
      status: $(`status-${save}`).value,
    }, e.target);
  }
  if (restore) {
    const [race, driver] = restore.split('-');
    changeResult('POST', `/api/results/${race}/${driver}/restore`, {}, e.target);
  }
});
function setCircuitMode(mode, renderNow = true) {
  state.circuitMode = mode;
  document.querySelectorAll('#circuits .modes button').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === mode);
    b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
  });
  const byDriver = mode === 'driver';
  [['circuit-driver-box', byDriver], ['circuit-note-driver', byDriver], ['circuit-table', byDriver],
   ['circuit-circuit-box', !byDriver], ['circuit-note-circuit', !byDriver], ['circuit-drivers-table', !byDriver]]
    .forEach(([id, visible]) => { $(id).hidden = !visible; });
  if (renderNow && state.ready && state.panel === 'circuits') render();
}
document.querySelectorAll('#circuits .modes button').forEach(b => b.addEventListener('click', () => setCircuitMode(b.dataset.mode)));

// ---- Global search: one box, grouped results, each result jumps to the right tab ----
const searchInput = $('search-input'), searchResults = $('search-results');
let searchTimer = null, searchVersion = 0;
function closeSearch() {
  searchVersion++;
  searchResults.hidden = true;
  searchResults.innerHTML = '';
  searchInput.setAttribute('aria-expanded', 'false');
}
function openPanel(panel, values = {}, mode) {
  Object.entries(values).forEach(([id, value]) => { $(id).value = String(value); });
  if (mode) setCircuitMode(mode, false);
  document.querySelector(`nav button[data-panel="${panel}"]`).click();
}
const years = (r) => r.first_year ? (r.first_year === r.last_year ? `${r.first_year}` : `${r.first_year}–${r.last_year}`) : 'no results yet';
function searchGroup(title, items, row) {
  return items.length ? `<div class="search-group"><h4>${title}</h4>${items.map(row).join('')}</div>` : '';
}
function searchHTML(data, query) {
  const html =
    searchGroup('Drivers', data.drivers, d => `<div class="search-row"><div><strong>${escapeHTML(d.name)}</strong><span>${escapeHTML(d.nationality)} · ${years(d)}</span></div>
      <div class="sponsor-edit"><button data-go="summary" data-id="${d.driver_id}" data-year="${d.last_year ?? ''}">Season summary</button><button data-go="finishes" data-id="${d.driver_id}">Circuit finishes</button></div></div>`) +
    searchGroup('Teams', data.teams, t => `<div class="search-row"><div><strong>${escapeHTML(t.team_name)}</strong><span>${escapeHTML(t.home_country)} · ${years(t)}</span></div>
      <button data-go="team" data-id="${t.team_id}">Team profile</button></div>`) +
    searchGroup('Circuits', data.circuits, c => `<div class="search-row"><div><strong>${escapeHTML(c.circuit_name)}</strong><span>${escapeHTML(c.country)}</span></div>
      <button data-go="circuit" data-id="${c.circuit_id}">Best drivers</button></div>`);
  return html || `<p class="search-empty">No drivers, teams or circuits match “${escapeHTML(query)}”.</p>`;
}
async function runSearch() {
  const query = searchInput.value.trim();
  if (query.length < 2) { closeSearch(); return; }
  const version = ++searchVersion;
  try {
    const data = await api(`/api/search?q=${encodeURIComponent(query)}`);
    if (version !== searchVersion) return;  // a newer keystroke superseded this request
    searchResults.innerHTML = searchHTML(data, query);
    searchResults.hidden = false;
    searchInput.setAttribute('aria-expanded', 'true');
  } catch (error) { if (version === searchVersion) message(error.message, true); }
}
searchInput.addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 200); });
searchInput.addEventListener('keydown', e => {
  if (e.key === 'Escape') { searchInput.value = ''; closeSearch(); }
  if (e.key === 'ArrowDown') { searchResults.querySelector('button')?.focus(); e.preventDefault(); }
});
searchResults.addEventListener('keydown', e => { if (e.key === 'Escape') { closeSearch(); searchInput.focus(); } });
document.addEventListener('click', e => { if (!e.target.closest('.search')) closeSearch(); });
searchResults.addEventListener('click', e => {
  const { go, id, year } = e.target.dataset;
  if (!go) return;
  clearTimeout(searchTimer);
  closeSearch();
  searchInput.value = '';
  if (go === 'summary') openPanel('summary', { 'summary-driver': id, ...(year ? { 'summary-season': year } : {}) });
  if (go === 'finishes') openPanel('circuits', { 'circuit-driver': id }, 'driver');
  if (go === 'team') openPanel('team', { 'team-select': id });
  if (go === 'circuit') openPanel('circuits', { 'circuit-select': id }, 'circuit');
});
function setRankingMode(mode) {
  state.rankingMode = mode;
  document.querySelectorAll('#rankings .modes button').forEach(b => {
    b.classList.toggle('active', b.dataset.mode === mode);
    b.setAttribute('aria-pressed', String(b.dataset.mode === mode));
  });
  const standings = mode === 'standings';
  [['ranking-table', standings], ['rankings-note-standings', standings], ['rankings-race-box', !standings], ['rankings-note-race', !standings], ['race-table', !standings]]
    .forEach(([id, visible]) => { $(id).hidden = !visible; });
  if (state.ready && state.panel === 'rankings') render();
}
document.querySelectorAll('#rankings .modes button').forEach(b => b.addEventListener('click', () => setRankingMode(b.dataset.mode)));
function applyOptions(data) {
  // Re-fill every dropdown, keeping the current choice when it still exists.
  const fill = (selector, items, makeOption, fallback) => document.querySelectorAll(selector).forEach(select => {
    const previous = select.value;
    select.innerHTML = items.map(makeOption).join('');
    select.value = [...select.options].some(o => o.value === previous) ? previous : fallback(items);
    select.disabled = !items.length;
  });
  fill('.season-filter', data.seasons, s => `<option value="${s.season_year}">${s.season_year} (${s.races} races)</option>`,
    items => String(items.find(s => s.races > 0)?.season_year || items[0]?.season_year || ''));
  fill('.driver', data.drivers, d => `<option value="${d.driver_id}">${escapeHTML(d.name)}</option>`,
    items => items.some(d => d.driver_id === 1) ? '1' : String(items[0]?.driver_id ?? ''));
  fill('.team', data.teams, t => `<option value="${t.team_id}">${escapeHTML(t.team_name)}</option>`,
    items => String(items.find(t => t.team_name === 'Red Bull')?.team_id ?? items[0]?.team_id ?? ''));
  fill('.circuit', data.circuits, c => `<option value="${c.circuit_id}">${escapeHTML(c.circuit_name)} (${escapeHTML(c.country)})</option>`,
    items => String(items.find(c => c.circuit_name.includes('Silverstone'))?.circuit_id ?? items[0]?.circuit_id ?? ''));
  fill('.season-pick', data.seasons, s => `<option value="${s.season_year}">${s.season_year}</option>`, items => String(items[0]?.season_year ?? ''));
  fill('.circuit-pick', data.circuits, c => `<option value="${c.circuit_id}">${escapeHTML(c.circuit_name)} (${escapeHTML(c.country)})</option>`, items => String(items[0]?.circuit_id ?? ''));
  fill('.team-pick', [{team_id: '', team_name: 'No team'}, ...data.teams], t => `<option value="${t.team_id}">${escapeHTML(t.team_name)}</option>`, () => '');
  document.querySelectorAll('.team-pick').forEach(s => { s.disabled = false; });
  state.seasonYears = data.seasons.map(s => s.season_year);
  state.teamList = data.teams;
  state.circuitList = data.circuits;
  state.raceSeason = null; state.rankRaceSeason = null;  // race lists may have changed
}
async function refreshOptions() { applyOptions(await api('/api/options')); }
async function initialize() {
  try {
    const data = await api('/api/options');
    applyOptions(data);
    state.pairOptions = data.pairs;
    populatePairs();
    state.ready = true;
    await render();
  } catch (e) { message(`Could not load the database: ${e.message} Refresh to retry.`, true); }
}
Object.entries(columns).forEach(([id, headings]) => table(id, headings, [], 'Loading data…'));
initialize();
