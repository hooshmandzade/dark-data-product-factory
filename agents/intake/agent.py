"""Intake: turns the request into a spec that says how to answer each question."""

from pathlib import Path

from factory.agent import base_agent
from factory.contracts import json_schema

HERE = Path(__file__).parent

# The message the agent gets. Yours to change, as long as the agent ends up writing output/spec.json.
TASK = f"""Read the request in input/issue.md. Write output/spec.json in this format:

{json_schema("spec")}

One entry in "questions" per numbered question of the request, with its id (Q1, Q2, ...).
Set "status" to "ready" when the data can answer every question."""


# --- Your levers. Uncomment one, run the benchmark, keep it if the score goes up. ---------------

# A tool is a plain Python function: its name, arguments and docstring are what the model sees.
# This one gives an overview of the data in one call. It needs the workspace, so it is made inside
# a function that gets it.
def list_tables_tool(workspace):
    def list_tables() -> str:
        """List the tables in data/ with their columns, and the values of columns with few distinct values
        (e.g. deelgemeente), so you see which groups the data covers."""
        import duckdb

        lines = []
        for f in sorted((workspace / "data").glob("*.csv")):
            con = duckdb.connect()
            con.execute(f"create view t as select * from read_csv_auto('{f}')")
            lines.append(f"{f.stem}: {f.open().readline().strip()}")
            for col, typ, *_ in con.execute("describe t").fetchall():
                if typ != "VARCHAR":
                    continue
                n = con.execute(f'select count(distinct "{col}") from t').fetchone()[0]
                if 1 < n <= 10:
                    vals = con.execute(f'select distinct "{col}" from t order by 1').fetchall()
                    lines.append(f"  {col} ({n} values): " + ", ".join(str(v[0]) for v in vals))
        return "\n".join(lines)
    return list_tables

def telraam_totals_tool(workspace):
    def telraam_totals(year: int, streets: list[str] | None = None) -> str:
        """Traffic totals per counted street for one year, from the Telraam counters
        (data/telraam_uren.csv joined to data/telraam_segmenten.csv).

        Applies the city's rule for valid hours: an hour counts only when uptime >= 0.5. Hours below
        that are left out entirely. Use this for any question about how much traffic of a kind
        (bike, car, heavy, pedestrian) a street had, or a mode's share of the traffic.

        year     calendar year in Brussels time (the timestamps are UTC), e.g. 2025
        streets  street names as in telraam_segmenten.straat; None for every counted street

        Returns one line per street: valid hours, the sums of bike, car, heavy and pedestrian, and
        bike_share = bike / (bike + car + heavy). Numbers are not rounded.
        """
        import duckdb

        data = workspace / "data"
        con = duckdb.connect()
        rows = con.execute(
            f"""
            select s.straat, count(*) as valid_hours, sum(u.bike) as bike, sum(u.car) as car,
                   sum(u.heavy) as heavy, sum(u.pedestrian) as pedestrian,
                   sum(u.bike) / nullif(sum(u.bike + u.car + u.heavy), 0) as bike_share
            from read_csv_auto('{data / "telraam_uren.csv"}') u
            join read_csv_auto('{data / "telraam_segmenten.csv"}') s using (segment_id)
            where u.uptime >= 0.5
              and year((u.date at time zone 'UTC') at time zone 'Europe/Brussels') = ?
              and (?::varchar[] is null or list_contains(?::varchar[], s.straat))
            group by s.straat order by s.straat
            """,
            [year, streets, streets],
        ).fetchall()
        if not rows:
            return f"no valid hours for year {year} and streets {streets}"
        head = "straat | valid_hours | bike | car | heavy | pedestrian | bike_share"
        return "\n".join([head] + [" | ".join(map(str, r)) for r in rows])
    return telraam_totals

def build(workspace):
    return base_agent(
        workspace,
        # Who the agent is and how it works. The city's rules from the interviews could go here,
        # or in a skill so implement and review can share them.
        instructions=(HERE / "instructions.md").read_text(),
        # skills=[HERE / "skills" / "leuven-rules"],   # a folder with a SKILL.md (name + description on top)
        tools=[telraam_totals_tool(workspace)],             # functions or Agno toolkits
        # effort="low",                                  # let the model reason first: low, medium or high
        # max_tool_calls=40,                             # the run stops after this many tool calls
    )
