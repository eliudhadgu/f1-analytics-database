"""
queries.py - read-only query functions behind the fan menu options.

Each q_* function takes parameters and returns rows. None of them call input() or
print(), so they can be reused by any front end (CLI today, a web UI later).
Optional filters append fixed SQL fragments; the user's values still go in as ? parameters.
"""
from db import query


def q_driver_standings(conn, year=None):
    sql = """
        SELECT season_year,
               RANK() OVER (PARTITION BY season_year ORDER BY total_points DESC) AS pos,
               driver_name, total_points, wins, podiums, races
        FROM Driver_Standings"""
    params = []
    if year is not None:                      # optional filter: fixed SQL fragment + bound value
        sql += " WHERE season_year = ?"
        params.append(year)
    return query(conn, sql + " ORDER BY season_year, pos, driver_name", params)


def q_constructor_standings(conn, year=None):
    sql = """
        SELECT season_year,
               RANK() OVER (PARTITION BY season_year ORDER BY total_points DESC) AS pos,
               team_name, total_points, wins
        FROM Constructor_Standings"""
    params = []
    if year is not None:
        sql += " WHERE season_year = ?"
        params.append(year)
    return query(conn, sql + " ORDER BY season_year, pos, team_name", params)


def _circuit_filter(driver_id, circuit_id, year_from, year_to):
    """Build the shared WHERE clause (fixed text) and its parameter list for option 4."""
    where = "WHERE res.driver_id = ? AND ra.circuit_id = ?"
    params = [driver_id, circuit_id]
    if year_from is not None:
        where += " AND s.season_year >= ?"
        params.append(year_from)
    if year_to is not None:
        where += " AND s.season_year <= ?"
        params.append(year_to)
    return where, params


_CIRCUIT_FROM = """
    FROM Result AS res
    JOIN Race   AS ra ON ra.race_id   = res.race_id
    JOIN Season AS s  ON s.season_id  = ra.season_id
    JOIN Team   AS t  ON t.team_id    = res.team_id"""


def q_circuit_results(conn, driver_id, circuit_id, year_from=None, year_to=None):
    where, params = _circuit_filter(driver_id, circuit_id, year_from, year_to)
    return query(conn, f"""
        SELECT s.season_year, ra.race_name, ra.race_date, t.team_name,
               res.grid_position AS grid, res.finish_position AS finish,
               res.points, res.status
        {_CIRCUIT_FROM} {where}
        ORDER BY ra.race_date""", params)


def q_circuit_summary(conn, driver_id, circuit_id, year_from=None, year_to=None):
    where, params = _circuit_filter(driver_id, circuit_id, year_from, year_to)
    return query(conn, f"""
        SELECT COUNT(*) AS starts,
               MIN(res.finish_position) AS best_finish,
               ROUND(AVG(res.finish_position), 1) AS avg_finish,
               COALESCE(SUM(res.points), 0) AS total_points,
               SUM(CASE WHEN res.finish_position = 1 THEN 1 ELSE 0 END) AS wins,
               SUM(CASE WHEN res.finish_position <= 3 THEN 1 ELSE 0 END) AS podiums
        {_CIRCUIT_FROM} {where}""", params)


def q_teammates(conn, driver_id, year=None):
    """Drivers who raced for the same team in the same race as `driver_id`."""
    sql = """
        SELECT DISTINCT d.driver_id, d.first_name, d.last_name, t.team_name
        FROM Result AS a
        JOIN Result AS b  ON b.race_id = a.race_id AND b.team_id = a.team_id
                         AND b.driver_id <> a.driver_id
        JOIN Driver AS d  ON d.driver_id = b.driver_id
        JOIN Team   AS t  ON t.team_id   = a.team_id
        JOIN Race   AS ra ON ra.race_id  = a.race_id
        JOIN Season AS s  ON s.season_id = ra.season_id
        WHERE a.driver_id = ?"""
    params = [driver_id]
    if year is not None:
        sql += " AND s.season_year = ?"
        params.append(year)
    return query(conn, sql + " ORDER BY d.last_name, d.first_name", params)


_H2H_FROM = """
    FROM Result AS a
    JOIN Result AS b  ON b.race_id = a.race_id AND b.team_id = a.team_id
    JOIN Race   AS ra ON ra.race_id = a.race_id
    JOIN Season AS s  ON s.season_id = ra.season_id
    WHERE a.driver_id = ? AND b.driver_id = ?"""


def q_h2h_races(conn, a_id, b_id, year=None):
    """Race-by-race comparison. A retirement (NULL finish) counts as behind any finish."""
    sql = f"""
        SELECT s.season_year, ra.round_number AS rnd, ra.race_name,
               a.finish_position AS finish_a, b.finish_position AS finish_b,
               a.points AS points_a, b.points AS points_b,
               CASE WHEN COALESCE(a.finish_position, 99) < COALESCE(b.finish_position, 99) THEN 'A'
                    WHEN COALESCE(a.finish_position, 99) > COALESCE(b.finish_position, 99) THEN 'B'
                    ELSE '-' END AS ahead
        {_H2H_FROM}"""
    params = [a_id, b_id]
    if year is not None:
        sql += " AND s.season_year = ?"
        params.append(year)
    return query(conn, sql + " ORDER BY ra.race_date", params)


def q_h2h_summary(conn, a_id, b_id, year=None):
    sql = f"""
        SELECT COUNT(*) AS races,
               COALESCE(SUM(a.points), 0) AS pts_a,  COALESCE(SUM(b.points), 0) AS pts_b,
               SUM(CASE WHEN a.finish_position = 1 THEN 1 ELSE 0 END) AS wins_a,
               SUM(CASE WHEN b.finish_position = 1 THEN 1 ELSE 0 END) AS wins_b,
               ROUND(AVG(a.finish_position), 1) AS avg_a, ROUND(AVG(b.finish_position), 1) AS avg_b,
               SUM(CASE WHEN COALESCE(a.finish_position, 99) < COALESCE(b.finish_position, 99)
                        THEN 1 ELSE 0 END) AS ahead_a,
               SUM(CASE WHEN COALESCE(a.finish_position, 99) > COALESCE(b.finish_position, 99)
                        THEN 1 ELSE 0 END) AS ahead_b
        {_H2H_FROM}"""
    params = [a_id, b_id]
    if year is not None:
        sql += " AND s.season_year = ?"
        params.append(year)
    return query(conn, sql, params)[0]


def q_team_engines(conn, team_id, on_date=None):
    sql = """
        SELECT es.supplier_name, ue.engine_model, ue.start_date,
               COALESCE(ue.end_date, 'present') AS end_date
        FROM Uses_Engine AS ue
        JOIN Engine_Supplier AS es ON es.supplier_id = ue.supplier_id
        WHERE ue.team_id = ?"""
    params = [team_id]
    if on_date:
        sql += " AND ue.start_date <= ? AND (ue.end_date IS NULL OR ue.end_date >= ?)"
        params += [on_date, on_date]
    return query(conn, sql + " ORDER BY ue.start_date", params)


def q_team_sponsors(conn, team_id, on_date=None):
    sql = """
        SELECT sp.sponsor_name, sp.industry, sb.start_date,
               COALESCE(sb.end_date, 'present') AS end_date
        FROM Sponsored_By AS sb
        JOIN Sponsor AS sp ON sp.sponsor_id = sb.sponsor_id
        WHERE sb.team_id = ?"""
    params = [team_id]
    if on_date:
        sql += " AND sb.start_date <= ? AND (sb.end_date IS NULL OR sb.end_date >= ?)"
        params += [on_date, on_date]
    return query(conn, sql + " ORDER BY sb.start_date, sp.sponsor_name", params)
