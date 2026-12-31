"""Follow the public example through the original parser."""
import datetime
import re

from dateutil.rrule import rrulestr

text = "RDATE;TZID=PROBE_FIXED;VALUE=DATE-TIME:20240115T093000"
zones = {
    "PROBE_FIXED": datetime.timezone(
        datetime.timedelta(hours=5, minutes=30), "PROBE_FIXED"
    )
}
name, value = text.split(":", 1)
print("name part:", repr(name))
print("value part:", repr(value))
print("property and parameters:", name.split(";"))
print("names found by the TZID pattern:", re.findall("TZID=(?P<name>[^:]+):", text))


def attempt(label, line):
    try:
        print(label, "->", list(rrulestr(line, forceset=True, tzids=zones)))
    except ValueError as error:
        print(label, "-> ValueError:", error)


attempt("the example", text)
attempt("RDATE without parameters", "RDATE:20240115T093000")
attempt("RDATE with VALUE only", "RDATE;VALUE=DATE-TIME:20240115T093000")
