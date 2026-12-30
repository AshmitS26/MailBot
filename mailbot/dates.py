import calendar
import re
from datetime import date, timedelta


def received_range(question,today):
    text = question.lower()
    # Dates qualifying an action refer to its due date, rather than the receipt date.
    if re.search(r"\b(due|deadline|happening|scheduled)\b",text) and not re.search(r"received|sent",text):
        return "", ""
    if "this week" in text:
        return today-timedelta(days=today.weekday()), today
    rolling = re.search(r"\b(?:last|past) (\d{1,3}) days?\b",text)
    if rolling:
        return today-timedelta(days=max(0,int(rolling[1])-1)),today
    if "last week" in text:
        monday = today-timedelta(days=today.weekday()+7)
        return monday,monday+timedelta(days=6)
    if "this month" in text:
        return today.replace(day=1),today
    if "last month" in text:
        end = today.replace(day=1)-timedelta(days=1)
        return end.replace(day=1),end
    for month,name in enumerate(calendar.month_name[1:],1):
        match = re.search(r"\b"+name.lower()+r"\b(?:\s+(\d{4}))?",text)
        if match:
            year = int(match[1]) if match[1] else today.year-int(month>today.month)
            if year>0:
                return date(year,month,1),date(year,month,calendar.monthrange(year,month)[1])
    return "", ""

