"""Implement: answers the questions of the spec from the data."""

from pathlib import Path

from factory.agent import base_agent

HERE = Path(__file__).parent

# The message the agent gets. Yours to change, as long as the agent ends up writing output/answers.json.
TASK = """Answer the questions in input/spec.json from the data in data/.

Write the code that computes the answers to output/analysis.py (Python with duckdb) or
output/analysis.sql, run it, and write the answers to output/answers.json in the format the
request asks for (input/issue.md, section "Answers").

If input/feedback.md exists, a reviewer sent your previous answers back: fix every finding."""


# --- Your levers. Uncomment one, run the benchmark, keep it if the score goes up. ---------------

# A tool is a plain Python function: its name, arguments and docstring are what the model sees.
# This one tells the agent whether answers.json has the shape the request asks for. It needs the
# workspace, so it is made inside a function that gets it.
# def check_answers_tool(workspace):
#     def check_answers() -> str:
#         """Check output/answers.json against the format in input/issue.md. Returns the problems, or OK."""
#         from factory.answers import load, shape_problems, template
#         issue = (workspace / "input" / "issue.md").read_text()
#         return "\n".join(shape_problems(load(workspace / "output" / "answers.json"), template(issue))) or "OK"
#     return check_answers

def traffic_counts_tool(workspace):
    con: list = []  # loaded on the first call, then reused

    def belgian_holidays(years):
        from datetime import date, timedelta

        days = set()
        for y in years:
            a, b, c = y % 19, y // 100, y % 100
            d, e = b // 4, b % 4
            g = (8 * b + 13) // 25
            h = (19 * a + b - d - g + 15) % 30
            i, k = c // 4, c % 4
            m = (a + 11 * h) // 319
            r = (2 * e + 2 * i - h - k + 32 + m) % 7
            month = (h - m + r + 90) // 25
            easter = date(y, month, (h - m + r + month + 19) % 32)
            days |= {date(y, 1, 1), date(y, 5, 1), date(y, 7, 21), date(y, 8, 15), date(y, 11, 1), date(y, 11, 11),
                     date(y, 12, 25), easter + timedelta(1), easter + timedelta(39), easter + timedelta(50)}
        return days

    def traffic_counts(year: int | None = None, deelgemeente: str | None = None, street: str | None = None,
                       start_hour: int = 0, end_hour: int = 24, weekdays_only: bool = False,
                       rain: str | None = None, rain_mm: float = 1.0, min_uptime: float = 0.5,
                       group_by: str = "deelgemeente") -> str:
        """Telraam counts of bikes, cars and heavy vehicles (telraam_uren joined to telraam_segmenten and weer).

        "Leuven" is the whole municipality: with deelgemeente=None (the default) the counters in all four
        deelgemeenten (Leuven, Kessel-Lo, Heverlee, Wilsele) are counted. Only pass deelgemeente when the
        request names one.

        year          calendar year in Brussels time, None for all years
        deelgemeente  one deelgemeente, or None for all
        street        one street (straat), or None for all
        start_hour, end_hour  Brussels local hours, start included and end excluded: 7 and 19 is 7:00 to 19:00
        weekdays_only an ordinary working day: Monday to Friday, without Belgian public holidays
        rain          "rain" keeps only days with more than rain_mm of rain (table weer), "dry" the other
                      days, None all days. Rain is per calendar day, not per hour.
        rain_mm       the rain threshold in mm: a day is rainy when neerslag_mm is MORE than this
        min_uptime    hours in which the counter was on for less than this share are left out (0.5 is the
                      rule; 0 keeps every hour, including those with no data)
        group_by      "total", "deelgemeente", "street", "month" or "day"

        Returns per group: bikes, cars, heavy (sums), bike_share (bikes / (bikes + cars + heavy)), days (days
        with data) and the mean per day of each (the sum per day, then the mean over the days: "an ordinary day").
        """
        import duckdb

        if group_by not in ("total", "deelgemeente", "street", "month", "day"):
            return "error: group_by must be total, deelgemeente, street, month or day"
        if rain not in (None, "rain", "dry"):
            return 'error: rain must be "rain", "dry" or None'
        if not con:
            c = duckdb.connect()
            for t in ("telraam_uren", "telraam_segmenten", "weer"):
                c.execute(f"create table {t} as select * from read_csv_auto('{workspace / 'data' / (t + '.csv')}')")
            c.execute("create view uren as select s.deelgemeente, s.straat, u.bike, u.car, u.heavy, u.uptime, "
                      "(u.date at time zone 'UTC') at time zone 'Europe/Brussels' as local "
                      "from telraam_uren u join telraam_segmenten s using (segment_id)")
            c.execute("create table feestdagen(d date)")
            years = [r[0] for r in c.execute("select distinct year(local) from uren").fetchall()]
            c.executemany("insert into feestdagen values (?)", [(d,) for d in sorted(belgian_holidays(years))])
            con.append(c)
        key = {"total": "'all'", "deelgemeente": "deelgemeente", "street": "straat",
               "month": "strftime(local, '%Y-%m')", "day": "cast(local as date)"}[group_by]
        sql = f"""
            with h as (
                select {key} as grp, cast(local as date) as d, bike, car, heavy from uren
                left join weer on weer.datum = cast(local as date)
                where (? is null or year(local) = ?) and (? is null or deelgemeente = ?) and (? is null or straat = ?)
                  and hour(local) >= ? and hour(local) < ? and uptime >= ?
                  and (not ? or (isodow(local) <= 5 and cast(local as date) not in (select d from feestdagen)))
                  and (? is null or (? = 'rain') = (weer.neerslag_mm > ?))
            ), per_day as (
                select grp, d, sum(bike) bike, sum(car) car, sum(heavy) heavy from h group by all
            )
            select grp, round(sum(bike), 2), round(sum(car), 2), round(sum(heavy), 2),
                   round(sum(bike) / nullif(sum(bike) + sum(car) + sum(heavy), 0), 4),
                   count(*), round(avg(bike), 2), round(avg(car), 2), round(avg(heavy), 2)
            from per_day group by grp order by grp"""
        rows = con[0].execute(sql, [year, year, deelgemeente, deelgemeente, street, street, start_hour, end_hour,
                                    min_uptime, weekdays_only, rain, rain, rain_mm]).fetchall()
        if not rows:
            return "no rows: check the filters (deelgemeente and street are case-sensitive)"
        head = f"{group_by}, bikes, cars, heavy, bike_share, days, bikes_per_day, cars_per_day, heavy_per_day"
        return head + "\n" + "\n".join(", ".join(str(v) for v in r) for r in rows)
    return traffic_counts


# An MCP server, e.g. Context7 for the current dbt and DuckDB documentation:
# from agno.tools.mcp import MCPTools
# docs = MCPTools(url="https://mcp.context7.com/mcp", transport="streamable-http")


def build(workspace):
    return base_agent(
        workspace,
        # Who the agent is and how it works: which tables to trust, how to join them, what to check
        # before answering (is every day counted once? do the totals add up?).
        instructions=(HERE / "instructions.md").read_text(),
        # skills=[HERE / "skills" / "leuven-data"],    # a folder with a SKILL.md (name + description on top)
        tools=[traffic_counts_tool(workspace)],          # functions, Agno toolkits or MCP servers (also check_answers_tool, docs)
        # effort="low",                                  # let the model reason first: low, medium or high
        # max_tool_calls=40,                             # the run stops after this many tool calls
    )
