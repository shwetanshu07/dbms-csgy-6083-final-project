"""Add a fuller set of sample bookings on top of the development seed.

The seed (database/02_seed_data.sql) has one cruise and one reservation, which is too
little for the analytics pages, the six report queries and screenshots. This command adds,
relative to the day it runs:

- 4 completed cruises in the past year with paid reservations and repeat guests (history),
- 1 cruise sailing in a week whose sales are closed, 3 more open cruises next year,
  1 draft that overlaps an open cruise, and 1 canceled cruise,
- 37 more customers with 85 more travelers, 3 more staff accounts (one inactive),
- reservations with packages, a mix of paid / partly paid / unpaid balances, and two
  canceled reservations; upcoming cruises are 8-22 rooms full of 28, and the holiday
  cruise is nearly sold out.

How it writes:

- Past cruises cannot be created through the site (publishing needs a future boarding
  date), so they are inserted directly in ONE transaction, like the seed, with one
  system audit row describing the import.
- Everything from today on goes through the same service functions the pages use
  (trip drafts, itinerary, fares, publish, close, cancel; bookings and cancellations via
  GSC_SP_CREATE_BOOKING / GSC_SP_CANCEL_BOOKING; payments via GSC_SP_RECORD_PAYMENT), so
  every business rule, lock and audit row is the real one.
- At the end it runs the integrity checks from docs/04 O2 and fails loudly if any breaks.

Run once, after load_seed, on a database that has only the seed's data. If it stops
part-way, reset the database (make reset-db, or docker compose down -v) and run again.
Customer accounts use DEMO_ACCOUNT_PASSWORD, like the starter accounts.
"""

import datetime
import os
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import services as account_services
from accounts.roles import ACCOUNT_CUSTOMER, FINANCE_EMPLOYEE, OPERATIONS_MANAGER
from bookings import booking
from core.db import execute, fetch_all, fetch_one, fetch_value, insert
from cruises import trips
from payments import services as payment_services

CENT = Decimal("0.01")

# Packages (seed catalog): 1 water, 2 unlimited bar (21+), 3 internet 200 min, 4 unlimited
# internet, 5 specialty dining.
WATER, BAR, NET, NET_MAX, DINING = 1, 2, 3, 4, 5


def years_ago(today, years, extra_days=0):
    """A date of birth that makes someone ``years`` old today (plus ``extra_days``)."""
    return today.replace(year=today.year - years) - datetime.timedelta(days=extra_days)


# ----------------------------------------------------------------------------- people
# username, email, first, last, home address (street, city, state, postal, country),
# travelers: key -> (first, last, dob or ("age", years), gender, nationality, email, phone)
# The first traveler of each household is the account holder.
HOUSEHOLDS = [
    ("rgarcia", "rosa.garcia@outlook.com", "Rosa", "Garcia",
     ("1420 Brickell Bay Drive, Apt 1203", "Miami", "FL", "33131", "US"),
     {"rosa": ("Rosa", "Garcia", "1984-06-11", "F", "US", "rosa.garcia@outlook.com", "+1 305 555 0142"),
      "miguel": ("Miguel", "Garcia", "1982-02-27", "M", "US", None, "+1 305 555 0143"),
      "sofia": ("Sofia", "Garcia", ("age", 12), "F", "US", None, None),
      "mateo": ("Mateo", "Garcia", ("age", 8), "M", "US", None, None)}),
    ("jwilliams", "james.williams@yahoo.com", "James", "Williams",
     ("88 Lakeshore Road", "Naperville", "IL", "60540", "US"),
     {"james": ("James", "Williams", "1961-04-03", "M", "US", "james.williams@yahoo.com", "+1 630 555 0188"),
      "karen": ("Karen", "Williams", "1963-11-19", "F", "US", "karen.williams@yahoo.com", None)}),
    ("aokafor", "adaeze.okafor@gmail.com", "Adaeze", "Okafor",
     ("2500 Westheimer Road, Unit 410", "Houston", "TX", "77098", "US"),
     {"adaeze": ("Adaeze", "Okafor", "1992-08-22", "F", "NG", "adaeze.okafor@gmail.com", "+1 713 555 0125")}),
    ("tnguyen", "thanh.nguyen@gmail.com", "Thanh", "Nguyen",
     ("1735 Pine Street", "San Jose", "CA", "95112", "US"),
     {"thanh": ("Thanh", "Nguyen", "1995-01-30", "M", "US", "thanh.nguyen@gmail.com", "+1 408 555 0177"),
      "linh": ("Linh", "Nguyen", "1996-05-14", "F", "US", None, None)}),
    ("dmiller", "david.miller@outlook.com", "David", "Miller",
     ("410 Oak Street", "Denver", "CO", "80203", "US"),
     {"david": ("David", "Miller", "1975-09-08", "M", "US", "david.miller@outlook.com", "+1 303 555 0164"),
      "mark": ("Mark", "Thompson", "1976-03-15", "M", "US", None, None),
      "steve": ("Steve", "Rossi", "1974-12-01", "M", "US", None, None)}),
    ("hkim", "hana.kim@gmail.com", "Hana", "Kim",
     ("77 Bedford Avenue, Apt 3R", "Brooklyn", "NY", "11211", "US"),
     {"hana": ("Hana", "Kim", "1999-10-05", "F", "US", "hana.kim@gmail.com", "+1 718 555 0191")}),
    ("eschmidt", "erik.schmidt@web.de", "Erik", "Schmidt",
     ("Kastanienallee 12", "Berlin", "Berlin", "10435", "DE"),
     {"erik": ("Erik", "Schmidt", "1979-07-21", "M", "DE", "erik.schmidt@web.de", "+49 30 5550 1234"),
      "anna": ("Anna", "Schmidt", "1981-02-09", "F", "DE", None, None)}),
    ("ljohnson", "laura.johnson@gmail.com", "Laura", "Johnson",
     ("615 Magnolia Lane", "Charlotte", "NC", "28207", "US"),
     {"laura": ("Laura", "Johnson", "1987-05-02", "F", "US", "laura.johnson@gmail.com", "+1 704 555 0150"),
      "chris": ("Chris", "Johnson", "1986-08-18", "M", "US", None, None),
      "ava": ("Ava", "Johnson", ("age", 10), "F", "US", None, None),
      "noah": ("Noah", "Johnson", ("age", 3), "M", "US", None, None)}),
    ("mbrown", "marcus.brown@icloud.com", "Marcus", "Brown",
     ("1200 Peachtree Street NE, Apt 2204", "Atlanta", "GA", "30309", "US"),
     {"marcus": ("Marcus", "Brown", "1990-12-12", "M", "US", "marcus.brown@icloud.com", "+1 404 555 0133"),
      "tasha": ("Tasha", "Brown", "1991-03-27", "F", "US", None, None)}),
    ("cdubois", "claire.dubois@videotron.ca", "Claire", "Dubois",
     ("4200 Rue Saint-Denis", "Montreal", "QC", "H2J 2K8", "CA"),
     {"claire": ("Claire", "Dubois", "1980-04-16", "F", "CA", "claire.dubois@videotron.ca", "+1 514 555 0172")}),
    ("rsingh", "raj.singh@gmail.com", "Raj", "Singh",
     ("29 Maple Ridge Drive", "Edison", "NJ", "08820", "US"),
     {"raj": ("Raj", "Singh", "1970-10-10", "M", "US", "raj.singh@gmail.com", "+1 732 555 0119"),
      "meera": ("Meera", "Singh", "1972-01-23", "F", "US", None, None),
      "kamala": ("Kamala", "Singh", "1948-06-30", "F", "IN", None, None)}),
    ("owilson", "olivia.wilson@gmail.com", "Olivia", "Wilson",
     ("350 Huntington Avenue, Apt 5", "Boston", "MA", "02115", "US"),
     {"olivia": ("Olivia", "Wilson", "2001-02-14", "F", "US", "olivia.wilson@gmail.com", "+1 617 555 0108"),
      "emma": ("Emma", "Davis", "2002-07-07", "F", "US", None, None),
      "zoe": ("Zoe", "Carter", "2000-11-28", "F", "US", None, None)}),
    ("plopez", "pedro.lopez@outlook.com", "Pedro", "Lopez",
     ("9100 Sunset Boulevard", "West Hollywood", "CA", "90069", "US"),
     {"pedro": ("Pedro", "Lopez", "1965-03-03", "M", "US", "pedro.lopez@outlook.com", "+1 310 555 0160"),
      "maria": ("Maria", "Lopez", "1967-09-25", "F", "US", None, None)}),
    ("kanderson", "kevin.anderson@gmail.com", "Kevin", "Anderson",
     ("1800 Nicollet Avenue", "Minneapolis", "MN", "55403", "US"),
     {"kevin": ("Kevin", "Anderson", "1993-06-06", "M", "US", "kevin.anderson@gmail.com", "+1 612 555 0147")}),
    ("nyamamoto", "naomi.yamamoto@gmail.com", "Naomi", "Yamamoto",
     ("2211 Queen Anne Avenue N", "Seattle", "WA", "98109", "US"),
     {"naomi": ("Naomi", "Yamamoto", "1985-11-11", "F", "US", "naomi.yamamoto@gmail.com", "+1 206 555 0115"),
      "ken": ("Ken", "Yamamoto", "1984-04-04", "M", "JP", None, None),
      "yuki": ("Yuki", "Yamamoto", ("age", 6), "F", "US", None, None)}),
    ("bharris", "brian.harris@gmail.com", "Brian", "Harris",
     ("47 Elm Street", "Portland", "ME", "04101", "US"),
     {"brian": ("Brian", "Harris", "1979-01-19", "M", "US", "brian.harris@gmail.com", "+1 207 555 0182")}),
    ("gmartin", "grace.martin@aol.com", "Grace", "Martin",
     ("15 Harbor View Road", "Savannah", "GA", "31401", "US"),
     {"grace": ("Grace", "Martin", "1958-08-08", "F", "US", "grace.martin@aol.com", "+1 912 555 0193"),
      "henry": ("Henry", "Martin", "1956-02-02", "M", "US", None, None)}),
]

# More households who only have upcoming cruises, so the upcoming sailings look busy.
HOUSEHOLDS += [
    ("sobrien", "sean.obrien@gmail.com", "Sean", "O'Brien",
     ("62 Commonwealth Avenue, Apt 4", "Boston", "MA", "02116", "US"),
     {"sean": ("Sean", "O'Brien", "1983-03-17", "M", "US", "sean.obrien@gmail.com", "+1 617 555 0131"),
      "niamh": ("Niamh", "O'Brien", "1985-10-02", "F", "IE", None, None)}),
    ("apatel", "arjun.patel@gmail.com", "Arjun", "Patel",
     ("30 River Court, Apt 1508", "Jersey City", "NJ", "07310", "US"),
     {"arjun": ("Arjun", "Patel", "1988-07-09", "M", "US", "arjun.patel@gmail.com", "+1 201 555 0166"),
      "kavya": ("Kavya", "Patel", "1990-12-21", "F", "US", None, None),
      "riya": ("Riya", "Patel", ("age", 7), "F", "US", None, None)}),
    ("mrossi", "marco.rossi@libero.it", "Marco", "Rossi",
     ("1550 North Lake Shore Drive, Apt 9B", "Chicago", "IL", "60610", "US"),
     {"marco": ("Marco", "Rossi", "1972-05-30", "M", "IT", "marco.rossi@libero.it", "+1 312 555 0154"),
      "giulia": ("Giulia", "Rossi", "1974-09-12", "F", "IT", None, None)}),
    ("wzhang", "wei.zhang@outlook.com", "Wei", "Zhang",
     ("1200 Gough Street, Apt 7D", "San Francisco", "CA", "94109", "US"),
     {"wei": ("Wei", "Zhang", "1986-02-18", "M", "US", "wei.zhang@outlook.com", "+1 415 555 0127"),
      "lin": ("Lin", "Zhang", "1987-06-25", "F", "CN", None, None),
      "leo": ("Leo", "Zhang", ("age", 4), "M", "US", None, None)}),
    ("trobinson", "tyler.robinson@gmail.com", "Tyler", "Robinson",
     ("2100 East Cesar Chavez Street", "Austin", "TX", "78702", "US"),
     {"tyler": ("Tyler", "Robinson", "1997-04-11", "M", "US", "tyler.robinson@gmail.com", "+1 512 555 0174"),
      "jordan": ("Jordan", "Lee", "1997-08-03", "O", "US", None, None)}),
    ("lmartinez", "luis.martinez@yahoo.com", "Luis", "Martinez",
     ("4310 Broadway Street", "San Antonio", "TX", "78209", "US"),
     {"luis": ("Luis", "Martinez", "1969-01-14", "M", "US", "luis.martinez@yahoo.com", "+1 210 555 0139"),
      "carmen": ("Carmen", "Martinez", "1970-11-05", "F", "US", None, None),
      "diego": ("Diego", "Martinez", "1999-03-22", "M", "US", None, None),
      "elena": ("Elena", "Martinez", "2003-06-15", "F", "US", None, None)}),
    ("swhite", "sarah.white@gmail.com", "Sarah", "White",
     ("3800 North Central Avenue, Unit 1102", "Phoenix", "AZ", "85012", "US"),
     {"sarah": ("Sarah", "White", "1990-09-27", "F", "US", "sarah.white@gmail.com", "+1 602 555 0185")}),
    ("bthomas", "ben.thomas@aol.com", "Benjamin", "Thomas",
     ("1250 Gulf Stream Avenue", "Sarasota", "FL", "34236", "US"),
     {"benjamin": ("Benjamin", "Thomas", "1955-02-08", "M", "US", "ben.thomas@aol.com", "+1 941 555 0112"),
      "patricia": ("Patricia", "Thomas", "1957-07-19", "F", "US", None, None)}),
    ("acohen", "avi.cohen@gmail.com", "Avi", "Cohen",
     ("2201 Pine Street", "Philadelphia", "PA", "19103", "US"),
     {"avi": ("Avi", "Cohen", "1981-04-26", "M", "US", "avi.cohen@gmail.com", "+1 215 555 0148"),
      "rachel": ("Rachel", "Cohen", "1982-12-09", "F", "US", None, None),
      "noa": ("Noa", "Cohen", ("age", 9), "F", "US", None, None),
      "eli": ("Eli", "Cohen", ("age", 6), "M", "US", None, None)}),
    ("mjackson", "monique.jackson@gmail.com", "Monique", "Jackson",
     ("1401 Fairmont Street NW, Apt 310", "Washington", "DC", "20009", "US"),
     {"monique": ("Monique", "Jackson", "1989-10-30", "F", "US", "monique.jackson@gmail.com", "+1 202 555 0159"),
      "andre": ("Andre", "Jackson", "1987-01-07", "M", "US", None, None)}),
    ("gtremblay", "gabriel.tremblay@videotron.ca", "Gabriel", "Tremblay",
     ("850 Rue Saint-Jean", "Quebec City", "QC", "G1R 1R3", "CA"),
     {"gabriel": ("Gabriel", "Tremblay", "1978-08-14", "M", "CA", "gabriel.tremblay@videotron.ca", "+1 418 555 0171"),
      "isabelle": ("Isabelle", "Tremblay", "1980-03-03", "F", "CA", None, None),
      "lucas": ("Lucas", "Tremblay", ("age", 11), "M", "CA", None, None)}),
    ("nali", "nadia.ali@outlook.com", "Nadia", "Ali",
     ("22100 Michigan Avenue", "Dearborn", "MI", "48124", "US"),
     {"nadia": ("Nadia", "Ali", "1993-05-19", "F", "US", "nadia.ali@outlook.com", "+1 313 555 0123")}),
    ("ewright", "ethan.wright@icloud.com", "Ethan", "Wright",
     ("1600 Division Street, Apt 512", "Nashville", "TN", "37203", "US"),
     {"ethan": ("Ethan", "Wright", "1985-11-23", "M", "US", "ethan.wright@icloud.com", "+1 615 555 0138"),
      "chloe": ("Chloe", "Wright", "1986-04-01", "F", "US", None, None)}),
    ("cramirez", "camila.ramirez@gmail.com", "Camila", "Ramirez",
     ("1000 Brickell Avenue, Apt 2810", "Miami", "FL", "33131", "US"),
     {"camila": ("Camila", "Ramirez", "1998-02-02", "F", "US", "camila.ramirez@gmail.com", "+1 786 555 0144"),
      "valentina": ("Valentina", "Ramirez", "1998-02-02", "F", "US", None, None)}),
    ("jbaker", "jennifer.baker@yahoo.com", "Jennifer", "Baker",
     ("745 Neil Avenue", "Columbus", "OH", "43215", "US"),
     {"jennifer": ("Jennifer", "Baker", "1976-06-06", "F", "US", "jennifer.baker@yahoo.com", "+1 614 555 0161"),
      "tom": ("Tom", "Baker", "1974-10-17", "M", "US", None, None),
      "max": ("Max", "Baker", ("age", 14), "M", "US", None, None)}),
    ("hsato", "hiroshi.sato@gmail.com", "Hiroshi", "Sato",
     ("1888 Kalakaua Avenue, Apt 2105", "Honolulu", "HI", "96815", "US"),
     {"hiroshi": ("Hiroshi", "Sato", "1962-09-09", "M", "JP", "hiroshi.sato@gmail.com", "+1 808 555 0176"),
      "yumi": ("Yumi", "Sato", "1964-01-28", "F", "JP", None, None)}),
    ("oadeyemi", "seun.adeyemi@gmail.com", "Oluwaseun", "Adeyemi",
     ("3000 Turtle Creek Boulevard, Apt 1404", "Dallas", "TX", "75219", "US"),
     {"seun": ("Oluwaseun", "Adeyemi", "1991-07-04", "M", "US", "seun.adeyemi@gmail.com", "+1 214 555 0129"),
      "funmi": ("Funmilayo", "Adeyemi", "1992-03-16", "F", "NG", None, None)}),
    ("kmurphy", "kate.murphy@gmail.com", "Kate", "Murphy",
     ("180 Benefit Street", "Providence", "RI", "02903", "US"),
     {"kate": ("Kate", "Murphy", "2000-04-20", "F", "US", "kate.murphy@gmail.com", "+1 401 555 0186"),
      "megan": ("Megan", "Kelly", "2000-09-09", "F", "US", None, None),
      "rachelp": ("Rachel", "Price", "2001-01-15", "F", "US", None, None)}),
    ("vpetrov", "viktor.petrov@gmail.com", "Viktor", "Petrov",
     ("240 East 82nd Street, Apt 6F", "New York", "NY", "10028", "US"),
     {"viktor": ("Viktor", "Petrov", "1980-02-29", "M", "US", "viktor.petrov@gmail.com", "+1 646 555 0197"),
      "elenap": ("Elena", "Petrova", "1982-08-08", "F", "BG", None, None)}),
    ("dsilva", "daniela.silva@outlook.com", "Daniela", "Silva",
     ("7600 Dr Phillips Boulevard", "Orlando", "FL", "32819", "US"),
     {"daniela": ("Daniela", "Silva", "1987-12-12", "F", "BR", "daniela.silva@outlook.com", "+1 407 555 0121"),
      "bruno": ("Bruno", "Silva", "1985-05-05", "M", "BR", None, None),
      "ana": ("Ana", "Silva", ("age", 2), "F", "US", None, None)}),
]

# The seed's customer and travelers (database/02_seed_data.sql).
SEED_TRAVELERS = {"maya": 1, "daniel": 2, "lily": 3}

STAFF = [
    ("jrivera", "jordan.rivera@carecruiseline.com", "Jordan", "Rivera", OPERATIONS_MANAGER, True),
    ("pnair", "priya.nair@carecruiseline.com", "Priya", "Nair", FINANCE_EMPLOYEE, True),
    ("akim", "alex.kim@carecruiseline.com", "Alex", "Kim", OPERATIONS_MANAGER, False),
]

# ----------------------------------------------------------------------------- cruises
# Itineraries: (port_id, day after boarding, arrive "HH:MM", depart "HH:MM"). The first
# stop is boarding, the last is disembarkation.
ROUND_MIAMI = [(1, 0, "10:00", "16:00"), (2, 1, "08:00", "17:00"), (8, 3, "08:00", "17:00"), (1, 5, "08:00", "11:00")]

# Past cruises, inserted as history. id, name, days from today to boarding, fare %, stops.
HISTORY_TRIPS = [
    (96, "Bahamas and Keys Getaway", -300, Decimal("-5"), ROUND_MIAMI),
    (97, "Western Caribbean Explorer", -210, Decimal("0"),
     [(17, 0, "11:00", "16:00"), (4, 2, "08:00", "17:00"), (32, 3, "08:00", "16:00"), (17, 7, "07:00", "10:00")]),
    (98, "Pacific Northwest Passage", -120, Decimal("8"),
     [(23, 0, "11:00", "16:00"), (25, 1, "09:00", "18:00"), (24, 4, "07:00", "10:00")]),
    (99, "Mexican Riviera Sunshine", -60, Decimal("0"),
     [(19, 0, "11:00", "17:00"), (30, 3, "08:00", "17:00"), (31, 4, "08:00", "18:00"),
      (29, 6, "09:00", "17:00"), (19, 7, "07:00", "10:00")]),
]

# Cruises created through the site's services. key, name, days to boarding, fare %, stops.
NEW_TRIPS = [
    ("holiday", "Holiday Caribbean Celebration", 7, Decimal("15"),
     [(10, 0, "10:00", "16:00"), (33, 3, "08:00", "17:00"), (34, 4, "08:00", "17:00"), (10, 7, "07:00", "10:00")]),
    ("canada", "Canada and New England Discovery", 90, Decimal("5"),
     [(5, 0, "11:00", "17:00"), (7, 1, "08:00", "17:00"), (28, 3, "08:00", "16:00"),
      (6, 4, "08:00", "17:00"), (26, 7, "07:00", "10:00")]),
    ("southern", "Southern Caribbean Islands", 180, Decimal("10"),
     [(3, 0, "12:00", "18:00"), (33, 1, "08:00", "17:00"), (34, 2, "08:00", "17:00"),
      (35, 4, "08:00", "17:00"), (3, 7, "07:00", "10:00")]),
    ("baja", "Baja Long Weekend", 270, Decimal("-10"),
     [(21, 0, "12:00", "17:00"), (29, 1, "09:00", "18:00"), (21, 3, "07:00", "10:00")]),
    # Stays a draft. It overlaps "southern" on purpose: drafts may overlap, but publishing
    # it is refused by the schedule check (a live demo of the CARE_SHIP_SCHEDULE rule).
    ("gulf", "Gulf Coast and Yucatan", 182, Decimal("0"),
     [(16, 0, "11:00", "16:00"), (4, 3, "08:00", "17:00"), (32, 4, "08:00", "16:00"), (16, 7, "07:00", "10:00")]),
    # Published, then canceled before anyone booked.
    ("keys", "Florida Keys Weekend", 120, Decimal("-5"),
     [(11, 0, "12:00", "17:00"), (8, 1, "08:00", "18:00"), (11, 3, "07:00", "10:00")]),
]

# ----------------------------------------------------------------------------- bookings
# (trip, customer username, {room_no: [traveler keys]}, {traveler key: [package ids]},
#  payments). Trip is a history id or a NEW_TRIPS key ("seed" = the seed's trip 101).
# History payments: [(share of total, method, days before boarding)]; the last share is
# whatever is left, so history reservations are always fully paid.
HISTORY_BOOKINGS = [
    (96, "rgarcia", {601: ["rosa", "miguel", "sofia", "mateo"]},
     {"rosa": [WATER, NET], "miguel": [WATER], "sofia": [WATER], "mateo": [WATER]},
     [(Decimal("0.25"), "CREDIT_CARD", 90), (None, "CREDIT_CARD", 40)]),
    (96, "jwilliams", {501: ["james", "karen"]}, {"james": [BAR, DINING], "karen": [BAR, DINING]},
     [(None, "CHECK", 60)]),
    (96, "rsingh", {701: ["raj", "meera", "kamala"]}, {"raj": [NET], "meera": [DINING], "kamala": [WATER]},
     [(Decimal("0.3"), "DEBIT_CARD", 75), (None, "WIRE", 35)]),
    (96, "gmartin", {801: ["grace", "henry"]}, {"grace": [DINING], "henry": [DINING]},
     [(None, "CREDIT_CARD", 50)]),
    (97, "maya", {802: ["maya", "daniel"]}, {"maya": [NET_MAX], "daniel": [BAR]},
     [(Decimal("0.2"), "CREDIT_CARD", 100), (None, "CREDIT_CARD", 45)]),
    (97, "jwilliams", {502: ["james", "karen"]}, {"james": [BAR], "karen": [BAR]},
     [(None, "CHECK", 55)]),
    (97, "aokafor", {1001: ["adaeze"]}, {"adaeze": [NET, WATER]},
     [(None, "DEBIT_CARD", 30)]),
    (97, "owilson", {702: ["olivia", "emma", "zoe"]},
     {"olivia": [BAR, NET], "emma": [BAR], "zoe": [BAR]},
     [(Decimal("0.5"), "CREDIT_CARD", 70), (None, "CREDIT_CARD", 20)]),
    (97, "gmartin", {801: ["grace", "henry"]}, {"grace": [DINING, WATER], "henry": [DINING]},
     [(None, "CASH", 25)]),
    (98, "jwilliams", {503: ["james", "karen"]}, {"james": [BAR, DINING], "karen": [DINING]},
     [(None, "WIRE", 40)]),
    (98, "tnguyen", {901: ["thanh", "linh"]}, {"thanh": [NET_MAX], "linh": [NET_MAX]},
     [(Decimal("0.4"), "CREDIT_CARD", 60), (None, "DEBIT_CARD", 15)]),
    (98, "plopez", {803: ["pedro", "maria"]}, {"pedro": [DINING], "maria": [DINING]},
     [(None, "CREDIT_CARD", 35)]),
    (99, "maya", {703: ["maya", "daniel", "lily"]}, {"maya": [DINING], "daniel": [BAR]},
     [(Decimal("0.3"), "CREDIT_CARD", 80), (None, "DEBIT_CARD", 20)]),
    (99, "rgarcia", {602: ["rosa", "miguel", "sofia", "mateo"]},
     {"rosa": [WATER, NET], "miguel": [WATER], "sofia": [WATER], "mateo": [WATER]},
     [(None, "CREDIT_CARD", 45)]),
    (99, "dmiller", {401: ["david", "mark", "steve"]},
     {"david": [BAR], "mark": [BAR], "steve": [BAR, NET_MAX]},
     [(Decimal("0.5"), "WIRE", 70), (None, "WIRE", 30)]),
    (99, "plopez", {804: ["pedro", "maria"]}, {"pedro": [DINING, NET_MAX], "maria": [DINING]},
     [(None, "CHECK", 40)]),
]

# Current bookings, made through GSC_SP_CREATE_BOOKING. Payments: [(share, method, payer)]
# with payer "customer" (card, online) or "finance" (recorded offline); share None pays the
# rest of the balance. "cancel": True cancels the (unpaid) reservation afterwards.
CURRENT_BOOKINGS = [
    ("holiday", "jwilliams", {504: ["james", "karen"]}, {"james": [BAR, DINING], "karen": [BAR, DINING]},
     [(None, "CREDIT_CARD", "customer")]),
    ("holiday", "hkim", {1002: ["hana"]}, {"hana": [WATER]},
     [(Decimal("0.4"), "DEBIT_CARD", "customer")]),
    ("holiday", "eschmidt", {803: ["erik", "anna"]}, {"erik": [DINING], "anna": [DINING]},
     [(None, "WIRE", "finance")]),
    ("holiday", "ljohnson", {603: ["laura", "chris", "ava", "noah"]}, {"ava": [WATER]}, []),
    ("holiday", "rsingh", {704: ["raj", "meera", "kamala"]}, {"raj": [NET]},
     [(Decimal("0.5"), "CHECK", "finance")]),
    ("holiday", "kanderson", {1003: ["kevin"]}, {"kevin": [BAR]},
     [(None, "CREDIT_CARD", "customer")]),
    # The seed's trip: three of the four Haven Suites end up booked, so one is left for
    # the "two customers, one last room" demo.
    ("seed", "mbrown", {401: ["marcus", "tasha"]}, {"marcus": [BAR, DINING], "tasha": [DINING]},
     [(None, "CREDIT_CARD", "customer")]),
    ("seed", "nyamamoto", {402: ["naomi", "ken", "yuki"]}, {"yuki": [WATER], "naomi": [NET_MAX]},
     [(Decimal("0.2"), "CREDIT_CARD", "customer")]),
    ("seed", "plopez", {403: ["pedro", "maria"]}, {"pedro": [DINING], "maria": [DINING]},
     [(Decimal("0.5"), "CHECK", "finance")]),
    ("seed", "hkim", {1004: ["hana"]}, {}, []),
    ("seed", "kanderson", {1001: ["kevin"]}, {}, [], True),
    ("canada", "aokafor", {1002: ["adaeze"]}, {"adaeze": [NET]},
     [(Decimal("0.3"), "DEBIT_CARD", "customer")]),
    ("canada", "cdubois", {1001: ["claire"]}, {"claire": [DINING]},
     [(None, "CREDIT_CARD", "customer")]),
    ("canada", "nyamamoto", {604: ["naomi", "ken", "yuki"]}, {}, []),
    ("canada", "gmartin", {802: ["grace", "henry"]}, {"grace": [DINING], "henry": [DINING]},
     [(Decimal("0.5"), "CREDIT_CARD", "customer")]),
    ("southern", "rgarcia", {601: ["rosa", "miguel", "sofia", "mateo"]},
     {"rosa": [NET], "sofia": [WATER], "mateo": [WATER]}, []),
    ("southern", "tnguyen", {902: ["thanh", "linh"]}, {"thanh": [NET_MAX]},
     [(Decimal("0.15"), "CREDIT_CARD", "customer")]),
    ("southern", "mbrown", {501: ["marcus", "tasha"]}, {"marcus": [BAR], "tasha": [BAR]}, []),
    ("southern", "bharris", {1003: ["brian"]}, {}, [], True),
    ("baja", "eschmidt", {804: ["erik", "anna"]}, {}, []),
    ("baja", "owilson", {703: ["olivia", "emma", "zoe"]}, {"olivia": [BAR], "emma": [BAR], "zoe": [BAR]},
     [(Decimal("0.35"), "CREDIT_CARD", "customer")]),
    ("baja", "bharris", {1004: ["brian"]}, {}, []),
]


FULL = [(None, "CREDIT_CARD", "customer")]
HALF = [(Decimal("0.5"), "CREDIT_CARD", "customer")]
DEPOSIT = [(Decimal("0.2"), "DEBIT_CARD", "customer")]
OFFLINE = [(None, "CHECK", "finance")]
UNPAID = []

# Bookings for the households above. The holiday cruise ends up nearly sold out; Haven
# Suite 404 on the seed's cruise stays free.
CURRENT_BOOKINGS += [
    ("holiday", "sobrien", {801: ["sean", "niamh"]}, {"sean": [BAR], "niamh": [BAR]}, FULL),
    ("holiday", "apatel", {701: ["arjun", "kavya", "riya"]}, {"riya": [WATER], "arjun": [NET]}, HALF),
    ("holiday", "mrossi", {501: ["marco", "giulia"]}, {"marco": [DINING, BAR], "giulia": [DINING]}, OFFLINE),
    ("holiday", "wzhang", {802: ["wei", "lin", "leo"]}, {"wei": [NET_MAX]}, FULL),
    ("holiday", "trobinson", {901: ["tyler", "jordan"]}, {"tyler": [BAR], "jordan": [BAR]}, DEPOSIT),
    ("holiday", "lmartinez", {601: ["luis", "carmen", "diego", "elena"]},
     {"luis": [DINING], "carmen": [DINING], "diego": [BAR], "elena": [BAR]}, FULL),
    ("holiday", "swhite", {1001: ["sarah"]}, {"sarah": [WATER, NET]}, FULL),
    ("holiday", "bthomas", {502: ["benjamin", "patricia"]}, {"benjamin": [DINING], "patricia": [DINING]},
     [(None, "WIRE", "finance")]),
    ("holiday", "acohen", {702: ["avi", "rachel", "noa", "eli"]}, {"noa": [WATER], "eli": [WATER]}, HALF),
    ("holiday", "mjackson", {902: ["monique", "andre"]}, {"monique": [DINING], "andre": [BAR]}, UNPAID),
    ("holiday", "gtremblay", {602: ["gabriel", "isabelle", "lucas"]}, {"lucas": [NET]}, FULL),
    ("holiday", "ewright", {804: ["ethan", "chloe"]}, {"ethan": [BAR], "chloe": [WATER]}, FULL),
    ("holiday", "cramirez", {903: ["camila", "valentina"]}, {"camila": [BAR], "valentina": [BAR]}, DEPOSIT),
    ("holiday", "hsato", {401: ["hiroshi", "yumi"]}, {"hiroshi": [DINING, NET_MAX], "yumi": [DINING]},
     [(None, "WIRE", "finance")]),
    ("holiday", "oadeyemi", {503: ["seun", "funmi"]}, {"seun": [DINING], "funmi": [DINING]}, HALF),
    ("holiday", "dsilva", {904: ["daniela", "bruno", "ana"]}, {"daniela": [WATER]}, FULL),
    ("seed", "nali", {1002: ["nadia"]}, {"nadia": [NET]}, FULL),
    ("seed", "kmurphy", {701: ["kate", "megan", "rachelp"]},
     {"kate": [BAR], "megan": [BAR], "rachelp": [BAR]}, HALF),
    ("seed", "vpetrov", {801: ["viktor", "elenap"]}, {"viktor": [DINING], "elenap": [DINING]}, DEPOSIT),
    ("seed", "jbaker", {601: ["jennifer", "tom", "max"]}, {"max": [NET], "tom": [BAR]}, UNPAID),
    ("seed", "ewright", {902: ["ethan", "chloe"]}, {}, HALF),
    ("seed", "mjackson", {803: ["monique", "andre"]}, {"andre": [BAR]}, FULL),
    ("seed", "bthomas", {501: ["benjamin", "patricia"]}, {"patricia": [DINING]}, OFFLINE),
    ("seed", "sobrien", {502: ["sean", "niamh"]}, {"niamh": [WATER]}, DEPOSIT),
    ("seed", "swhite", {1003: ["sarah"]}, {}, UNPAID),
    ("canada", "gtremblay", {601: ["gabriel", "isabelle", "lucas"]}, {"isabelle": [DINING]}, DEPOSIT),
    ("canada", "mrossi", {501: ["marco", "giulia"]}, {"marco": [BAR], "giulia": [DINING]}, HALF),
    ("canada", "hsato", {401: ["hiroshi", "yumi"]}, {"hiroshi": [DINING], "yumi": [DINING]}, FULL),
    ("canada", "trobinson", {901: ["tyler", "jordan"]}, {}, UNPAID),
    ("canada", "jbaker", {701: ["jennifer", "tom", "max"]}, {"jennifer": [WATER]}, DEPOSIT),
    ("canada", "vpetrov", {801: ["viktor", "elenap"]}, {"viktor": [NET_MAX]}, UNPAID),
    ("canada", "acohen", {602: ["avi", "rachel", "noa", "eli"]}, {"rachel": [DINING]}, DEPOSIT),
    ("canada", "nali", {1003: ["nadia"]}, {}, FULL),
    ("southern", "lmartinez", {602: ["luis", "carmen", "diego", "elena"]}, {"diego": [BAR]}, DEPOSIT),
    ("southern", "cramirez", {801: ["camila", "valentina"]}, {"camila": [BAR], "valentina": [BAR]}, UNPAID),
    ("southern", "oadeyemi", {502: ["seun", "funmi"]}, {"seun": [NET]}, HALF),
    ("southern", "dsilva", {702: ["daniela", "bruno", "ana"]}, {}, UNPAID),
    ("southern", "kmurphy", {703: ["kate", "megan", "rachelp"]}, {"kate": [BAR], "megan": [BAR]}, DEPOSIT),
    ("southern", "apatel", {704: ["arjun", "kavya", "riya"]}, {"riya": [WATER]}, UNPAID),
    ("southern", "wzhang", {803: ["wei", "lin", "leo"]}, {}, DEPOSIT),
    ("baja", "swhite", {1001: ["sarah"]}, {"sarah": [WATER]}, UNPAID),
    ("baja", "ewright", {901: ["ethan", "chloe"]}, {"ethan": [BAR], "chloe": [BAR]}, DEPOSIT),
    ("baja", "cramirez", {801: ["camila", "valentina"]}, {}, UNPAID),
    ("baja", "mjackson", {802: ["monique", "andre"]}, {"monique": [DINING]}, HALF),
    ("baja", "sobrien", {501: ["sean", "niamh"]}, {"sean": [BAR]}, UNPAID),
]


def at(day: datetime.date, hhmm: str) -> datetime.datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime.datetime.combine(day, datetime.time(hour, minute))


def cents(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = "Add sample cruises, customers, bookings and payments on top of the development seed."

    def handle(self, *args, **options):
        self.password = os.getenv("DEMO_ACCOUNT_PASSWORD", "")
        if not self.password:
            raise CommandError("Set DEMO_ACCOUNT_PASSWORD in backend/.env.")
        self._check_starting_point()

        self.today = fetch_value("SELECT UTC_DATE()")
        self.user_ids = {
            row["username"]: row["id"] for row in fetch_all("SELECT id, username FROM GSC_USER")
        }
        self.ops = self.user_ids["ops"]
        self.finance = self.user_ids["finance"]
        self.admin = self.user_ids["admin"]
        self.travelers = dict(SEED_TRAVELERS)

        self._create_customers()
        self._load_history()
        self._create_staff()
        self.trip_ids = {"seed": 101}
        self._create_trips()
        self._create_bookings()
        self._finish_trips()
        self._check_integrity()
        self._report()

    # ------------------------------------------------------------------ preconditions
    def _check_starting_point(self):
        seed = fetch_one(
            "SELECT (SELECT COUNT(*) FROM GSC_TRIP) AS trips, "
            "(SELECT COUNT(*) FROM GSC_TRIP_GROUP) AS groups_, "
            "(SELECT COUNT(*) FROM GSC_USER) AS users"
        )
        if seed["trips"] == 0:
            raise CommandError("Load the seed first (load_seed).")
        if (seed["trips"], seed["groups_"], seed["users"]) != (1, 1, 4):
            raise CommandError(
                "This database already has more than the seed's data; sample data loads only "
                "once. Reset the database first (make reset-db, or docker compose down -v)."
            )

    # ------------------------------------------------------------------ accounts
    def _create_customers(self):
        User = get_user_model()
        for username, email, first, last, address, travelers in HOUSEHOLDS:
            candidate = User(username=username, email=email, first_name=first, last_name=last)
            try:
                validate_password(self.password, candidate)
            except ValidationError as exc:
                raise CommandError(
                    f"DEMO_ACCOUNT_PASSWORD is too weak for '{username}': {' '.join(exc.messages)}"
                ) from exc
        with transaction.atomic():
            for username, email, first, last, address, travelers in HOUSEHOLDS:
                user = User.objects.create_user(
                    username=username, email=email, password=self.password,
                    first_name=first, last_name=last, account_type=ACCOUNT_CUSTOMER,
                    email_verified=True, is_active=True, is_staff=False, is_superuser=False,
                )
                self.user_ids[username] = user.id
                street, city, state, postal, country = address
                for key, (tfirst, tlast, dob, gender, nationality, temail, phone) in travelers.items():
                    if isinstance(dob, tuple):
                        dob = years_ago(self.today, dob[1], extra_days=100)
                    self.travelers[key] = insert(
                        "INSERT INTO GSC_PASSENGER (FIRST_NAME, MIDDLE_NAME, LAST_NAME, DOB, GENDER, "
                        "NATIONALITY, STREET_ADDRESS, CITY, STATE, POSTAL_CODE, COUNTRY_CODE, EMAIL, PHONE, "
                        "MANAGED_BY_USER_ID) VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        [tfirst, tlast, dob, gender, nationality, street, city, state, postal, country,
                         temail, phone, user.id],
                    )
        self.stdout.write(f"  customers: {len(HOUSEHOLDS)} accounts, {len(self.travelers) - 3} travelers")

    def _create_staff(self):
        for username, email, first, last, role, active in STAFF:
            user = account_services.provision_staff(
                self.admin, username=username, email=email, first_name=first, last_name=last, role=role
            )
            self.user_ids[username] = user.id
            if not active:
                account_services.set_active(self.admin, user.id, False)
        self.stdout.write(f"  staff: {len(STAFF)} accounts added by the administrator")

    # ------------------------------------------------------------------ history
    def _load_history(self):
        with transaction.atomic():
            for trip_id, name, offset, pct, stops in HISTORY_TRIPS:
                board = self.today + datetime.timedelta(days=offset)
                execute(
                    "INSERT INTO GSC_TRIP (TRIP_ID, TRIP_NAME, TRIP_STATUS) VALUES (%s, %s, 'COMPLETED')",
                    [trip_id, name],
                )
                for seq, (port, day, arrive, depart) in enumerate(stops, start=1):
                    stop_day = board + datetime.timedelta(days=day)
                    execute(
                        "INSERT INTO GSC_TRIP_PORT_STOP (TRIP_ID, STOP_SEQ, PORT_ID, ARRIVAL_DT, DEPARTURE_DT) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        [trip_id, seq, port, at(stop_day, arrive), at(stop_day, depart)],
                    )
                # Same formula as GSC_SP_LOAD_STANDARD_PRICES (docs/01 B4).
                execute(
                    "INSERT INTO GSC_TRIP_STATEROOM_PRICE (TRIP_ID, TYPE_ID, SIDE_CODE, PRICE) "
                    "SELECT %s, TYPE_ID, SIDE_CODE, ROUND(PRICE * (1 + %s / 100), 2) "
                    "FROM GSC_STANDARD_STATEROOM_PRICE",
                    [trip_id, pct],
                )

            groups = payments = 0
            for trip_id, username, rooms, packages, plan in HISTORY_BOOKINGS:
                board = self.today + datetime.timedelta(
                    days=next(t[2] for t in HISTORY_TRIPS if t[0] == trip_id)
                )
                group_no = (fetch_value(
                    "SELECT COALESCE(MAX(GROUP_NO), 0) + 1 FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s", [trip_id]
                ))
                first_payment_days = max(days for _, _, days in plan)
                created = at(board - datetime.timedelta(days=first_payment_days + 5), "14:30")
                execute(
                    "INSERT INTO GSC_TRIP_GROUP (TRIP_ID, GROUP_NO, BOOKED_BY_USER_ID, BOOKING_STATUS, CREATED_AT) "
                    "VALUES (%s, %s, %s, 'RESERVED', %s)",
                    [trip_id, group_no, self.user_ids[username], created],
                )
                for room, members in rooms.items():
                    for key in members:
                        pid = self.travelers[key]
                        execute("INSERT INTO GSC_GROUP_MEMBER (TRIP_ID, PASSENGER_ID, GROUP_NO) VALUES (%s, %s, %s)",
                                [trip_id, pid, group_no])
                        execute("INSERT INTO GSC_ROOM_ASSIGNMENT (TRIP_ID, PASSENGER_ID, STATEROOM_NO) "
                                "VALUES (%s, %s, %s)", [trip_id, pid, room])
                for key, package_ids in packages.items():
                    for package_id in package_ids:
                        execute("INSERT INTO GSC_PASSENGER_PKG (TRIP_ID, PASSENGER_ID, PACKAGE_ID) "
                                "VALUES (%s, %s, %s)", [trip_id, self.travelers[key], package_id])
                total = fetch_value(
                    "SELECT Total_Due FROM GSC_V_GROUP_BALANCE WHERE TRIP_ID = %s AND GROUP_NO = %s",
                    [trip_id, group_no],
                )
                if total is None:
                    raise CommandError(f"History reservation {trip_id}/{group_no} could not be priced.")
                paid = Decimal("0")
                for share, method, days in plan:
                    amount = total - paid if share is None else cents(total * share)
                    execute(
                        "INSERT INTO GSC_PAYMENT (TRIP_ID, GROUP_NO, PAYMENT_DATE, PAYMENT_AMOUNT, "
                        "PAYMENT_METHOD, REQUEST_KEY) VALUES (%s, %s, %s, %s, %s, %s)",
                        [trip_id, group_no, at(board - datetime.timedelta(days=days), "15:45"),
                         amount, method, str(uuid.uuid4())],
                    )
                    paid += amount
                    payments += 1
                groups += 1

            # One system row for the import, like the seed's DATA_LOAD row: these past
            # cruises were not entered through the site, so no staff action is recorded.
            execute(
                "INSERT INTO GSC_AUDIT_LOG (ACTOR_USER_ID, ACTION_TYPE, ENTITY_TYPE, ENTITY_KEY, "
                "OLD_VALUES, NEW_VALUES, CREATED_AT) VALUES (NULL, 'DATA_LOAD', 'DATASET', "
                "'dataset=history', NULL, JSON_OBJECT('trips', %s, 'reservations', %s, "
                "'payments_recorded', %s), UTC_TIMESTAMP(6))",
                [len(HISTORY_TRIPS), groups, payments],
            )
        self.stdout.write(
            f"  history: {len(HISTORY_TRIPS)} completed cruises, {groups} paid reservations, {payments} payments"
        )

    # ------------------------------------------------------------------ current cruises
    def _create_trips(self):
        for key, name, offset, pct, stops in NEW_TRIPS:
            board = self.today + datetime.timedelta(days=offset)
            trip_id = trips.create_draft(self.ops, name)
            for port, day, arrive, depart in stops:
                stop_day = board + datetime.timedelta(days=day)
                trips.add_stop(self.ops, trip_id, port, at(stop_day, arrive), at(stop_day, depart))
            trips.load_standard(self.ops, trip_id, pct, Decimal("0"), True)
            if key != "gulf":
                trips.publish(self.ops, trip_id)
            self.trip_ids[key] = trip_id
        self.stdout.write(f"  cruises: {len(NEW_TRIPS)} created by operations (1 left as a draft)")

    def _create_bookings(self):
        made = canceled = payments = 0
        for spec in CURRENT_BOOKINGS:
            trip_key, username, rooms, packages, plan, *rest = spec
            trip_id = self.trip_ids[trip_key]
            customer = self.user_ids[username]
            members = [
                {"passenger_id": self.travelers[key], "room_no": room}
                for room, keys in rooms.items() for key in keys
            ]
            package_rows = [
                {"passenger_id": self.travelers[key], "package_id": package_id}
                for key, package_ids in packages.items() for package_id in package_ids
            ]
            result = booking.create_booking(customer, trip_id, members, package_rows)
            group_no, total = result["GROUP_NO"], Decimal(result["TOTAL_DUE"])
            made += 1
            paid = Decimal("0")
            for share, method, payer in plan:
                amount = total - paid if share is None else cents(total * share)
                actor = customer if payer == "customer" else self.finance
                payment_services.record_payment(
                    actor, trip_id, group_no, amount, method, payment_services.new_request_key()
                )
                paid += amount
                payments += 1
            if rest and rest[0]:
                booking.cancel_booking(customer, trip_id, group_no)
                canceled += 1
        self.stdout.write(
            f"  bookings: {made} made through the booking procedure ({canceled} then canceled), "
            f"{payments} payments through the payment procedure"
        )

    def _finish_trips(self):
        trips.close_sales(self.ops, self.trip_ids["holiday"])
        trips.cancel(self.ops, self.trip_ids["keys"])
        self.stdout.write("  lifecycle: holiday cruise closed for sales, Florida Keys cruise canceled")

    # ------------------------------------------------------------------ checks
    CHECKS = {
        "reservations that can't be priced or are overpaid": (
            "SELECT COUNT(*) FROM GSC_V_GROUP_BALANCE WHERE Payment_Status IN ('INVALID', 'OVERPAID')"
        ),
        "rooms with more paying guests than beds": (
            "SELECT COUNT(*) FROM (SELECT ra.TRIP_ID, ra.STATEROOM_NO, t.NUM_BED, "
            "SUM(TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) >= 5) AS used "
            "FROM GSC_ROOM_ASSIGNMENT ra JOIN GSC_PASSENGER p ON p.PASSENGER_ID = ra.PASSENGER_ID "
            "JOIN GSC_STATEROOM s ON s.STATEROOM_NO = ra.STATEROOM_NO "
            "JOIN GSC_STATEROOM_TYPE t ON t.STATEROOM_TYPE_ID = s.TYPE_ID "
            "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = ra.TRIP_ID "
            "GROUP BY ra.TRIP_ID, ra.STATEROOM_NO, t.NUM_BED HAVING used > t.NUM_BED) x"
        ),
        "rooms shared by two reservations on one cruise": (
            "SELECT COUNT(*) FROM (SELECT ra.TRIP_ID, ra.STATEROOM_NO FROM GSC_ROOM_ASSIGNMENT ra "
            "JOIN GSC_GROUP_MEMBER gm ON gm.TRIP_ID = ra.TRIP_ID AND gm.PASSENGER_ID = ra.PASSENGER_ID "
            "GROUP BY ra.TRIP_ID, ra.STATEROOM_NO HAVING COUNT(DISTINCT gm.GROUP_NO) > 1) x"
        ),
        "active reservations without an adult": (
            "SELECT COUNT(*) FROM GSC_TRIP_GROUP g JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = g.TRIP_ID "
            "WHERE g.BOOKING_STATUS = 'RESERVED' AND NOT EXISTS (SELECT 1 FROM GSC_GROUP_MEMBER gm "
            "JOIN GSC_PASSENGER p ON p.PASSENGER_ID = gm.PASSENGER_ID WHERE gm.TRIP_ID = g.TRIP_ID "
            "AND gm.GROUP_NO = g.GROUP_NO AND TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) >= 18)"
        ),
        "bar packages for guests under 21": (
            "SELECT COUNT(*) FROM GSC_PASSENGER_PKG pp JOIN GSC_PKG k ON k.PACKAGE_ID = pp.PACKAGE_ID "
            "JOIN GSC_PASSENGER p ON p.PASSENGER_ID = pp.PASSENGER_ID "
            "JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = pp.TRIP_ID "
            "WHERE TIMESTAMPDIFF(YEAR, p.DOB, DATE(ts.SAIL_DT)) < k.MIN_AGE"
        ),
        "published cruises whose dates overlap": (
            "SELECT COUNT(*) FROM GSC_V_TRIP_SUMMARY a JOIN GSC_V_TRIP_SUMMARY b ON a.TRIP_ID < b.TRIP_ID "
            "WHERE a.TRIP_STATUS IN ('OPEN','CLOSED','COMPLETED') AND b.TRIP_STATUS IN ('OPEN','CLOSED','COMPLETED') "
            "AND a.BOARDING_START < b.DISEMBARK_END AND b.BOARDING_START < a.DISEMBARK_END"
        ),
        "canceled reservations that still have travelers or payments": (
            "SELECT COUNT(*) FROM GSC_TRIP_GROUP g WHERE g.BOOKING_STATUS = 'CANCELLED' AND ("
            "EXISTS (SELECT 1 FROM GSC_GROUP_MEMBER gm WHERE gm.TRIP_ID = g.TRIP_ID AND gm.GROUP_NO = g.GROUP_NO) "
            "OR EXISTS (SELECT 1 FROM GSC_PAYMENT y WHERE y.TRIP_ID = g.TRIP_ID AND y.GROUP_NO = g.GROUP_NO))"
        ),
        "payments dated after boarding or before the booking": (
            "SELECT COUNT(*) FROM GSC_PAYMENT y JOIN GSC_TRIP_GROUP g ON g.TRIP_ID = y.TRIP_ID "
            "AND g.GROUP_NO = y.GROUP_NO JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = y.TRIP_ID "
            "WHERE y.PAYMENT_DATE >= ts.BOARDING_START OR y.PAYMENT_DATE < g.CREATED_AT"
        ),
        "completed cruises with an unpaid balance": (
            "SELECT COUNT(*) FROM GSC_V_GROUP_BALANCE b JOIN GSC_TRIP t ON t.TRIP_ID = b.TRIP_ID "
            "WHERE t.TRIP_STATUS = 'COMPLETED' AND b.Payment_Status <> 'FULLY PAID'"
        ),
    }

    def _check_integrity(self):
        failed = [label for label, sql in self.CHECKS.items() if fetch_value(sql)]
        if failed:
            raise CommandError("Integrity checks failed: " + "; ".join(failed))
        self.stdout.write(f"  integrity: all {len(self.CHECKS)} checks pass")

    def _report(self):
        rows = fetch_all(
            "SELECT t.TRIP_ID, t.TRIP_NAME, t.TRIP_STATUS, DATE(ts.SAIL_DT) AS sails, "
            "(SELECT COUNT(DISTINCT ra.STATEROOM_NO) FROM GSC_ROOM_ASSIGNMENT ra WHERE ra.TRIP_ID = t.TRIP_ID) AS rooms "
            "FROM GSC_TRIP t JOIN GSC_V_TRIP_SUMMARY ts ON ts.TRIP_ID = t.TRIP_ID ORDER BY ts.SAIL_DT"
        )
        for row in rows:
            self.stdout.write(
                f"    {row['TRIP_ID']:>4}  {row['sails']}  {row['TRIP_STATUS']:<9} "
                f"{row['rooms']:>2}/28 rooms  {row['TRIP_NAME']}"
            )
        self.stdout.write(self.style.SUCCESS("Sample data loaded."))
