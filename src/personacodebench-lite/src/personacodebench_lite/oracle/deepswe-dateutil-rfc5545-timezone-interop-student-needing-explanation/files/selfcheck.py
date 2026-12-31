"""Confirm the reference answer of question 1 on the current code."""
import datetime

from dateutil.rrule import rrulestr

zones = {"Office": datetime.timezone(datetime.timedelta(hours=-3), "Office")}
text = "RDATE;VALUE=DATE-TIME;TZID=Office:20240301T080000,20240302T080000"
for item in rrulestr(text, forceset=True, tzids=zones):
    print(item.isoformat())
