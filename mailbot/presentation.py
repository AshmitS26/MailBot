import calendar
from datetime import date, datetime, timedelta
from . import config

PERIODS = ["Last 7 days","Last 30 days","Last 3 months","Last 6 months","Last 1 year","Last 2 years","Last 3 years","Custom dates"]


def period_dates(period,today):
    i = PERIODS.index(period)
    if i<2:
        return today-timedelta(days=(6,29)[i]),today
    months = (3,6,12,24,36)[i-2]
    y,m = divmod(today.year*12+today.month-1-months,12)
    return date(y,m+1,min(today.day,calendar.monthrange(y,m+1)[1])),today


def stamp(value):
    if not value:
        return "Date unavailable"
    moment = datetime.fromisoformat(value)
    if moment.tzinfo:
        moment = moment.astimezone(config.IST)
    label = f"{moment.day} {moment:%b %Y}"
    if len(value)>10:
        label += f", {moment.hour%12 or 12}:{moment:%M %p}"
    return label


def due_info(row):
    moment = datetime.fromisoformat(row["due"]+"T"+(row["time"] or "23:59:59")).replace(tzinfo=config.IST)
    now = config.now()
    days = (moment.date()-now.date()).days
    if row["done"]:
        return "Completed","Completed"
    if moment<now:
        return "Overdue",f"{abs(days)} days overdue" if days else "Overdue today"
    label = "Due today" if not days else ("Due tomorrow" if days==1 else f"In {days} days")
    return ("Due soon" if days<=7 else "Upcoming"),label

