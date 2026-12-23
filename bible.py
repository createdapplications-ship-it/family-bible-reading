"""Yearly reading plan and jw.org links."""
from datetime import date, timedelta

DAYS = 365
BOOKS = [
    ("Genesis", 50), ("Exodus", 40), ("Leviticus", 27), ("Numbers", 36), ("Deuteronomy", 34),
    ("Joshua", 24), ("Judges", 21), ("Ruth", 4), ("1 Samuel", 31), ("2 Samuel", 24),
    ("1 Kings", 22), ("2 Kings", 25), ("1 Chronicles", 29), ("2 Chronicles", 36), ("Ezra", 10),
    ("Nehemiah", 13), ("Esther", 10), ("Job", 42), ("Psalms", 150), ("Proverbs", 31),
    ("Ecclesiastes", 12), ("Song of Solomon", 8), ("Isaiah", 66), ("Jeremiah", 52),
    ("Lamentations", 5), ("Ezekiel", 48), ("Daniel", 12), ("Hosea", 14), ("Joel", 3),
    ("Amos", 9), ("Obadiah", 1), ("Jonah", 4), ("Micah", 7), ("Nahum", 3), ("Habakkuk", 3),
    ("Zephaniah", 3), ("Haggai", 2), ("Zechariah", 14), ("Malachi", 4), ("Matthew", 28),
    ("Mark", 16), ("Luke", 24), ("John", 21), ("Acts", 28), ("Romans", 16),
    ("1 Corinthians", 16), ("2 Corinthians", 13), ("Galatians", 6), ("Ephesians", 6),
    ("Philippians", 4), ("Colossians", 4), ("1 Thessalonians", 5), ("2 Thessalonians", 3),
    ("1 Timothy", 6), ("2 Timothy", 4), ("Titus", 3), ("Philemon", 1), ("Hebrews", 13),
    ("James", 5), ("1 Peter", 5), ("2 Peter", 3), ("1 John", 5), ("2 John", 1), ("3 John", 1),
    ("Jude", 1), ("Revelation", 22),
]
LANGUAGES = {"English": "E", "Tagalog": "TG"}

# Every chapter in order: (book number, book name, chapter number)
ALL = [(n, name, ch) for n, (name, total) in enumerate(BOOKS, 1) for ch in range(1, total + 1)]


def chapters(day):
    """Chapters for plan day 1 to 365. Each day has 3 or 4."""
    return ALL[(day - 1) * len(ALL) // DAYS: day * len(ALL) // DAYS]


def chapter_name(c):
    return f"{c[1]} {c[2]}"


def summary(day):
    """Short label, for example 'Genesis 1-3' or 'Ruth 3-4, 1 Samuel 1'."""
    spans = []
    for _, book, ch in chapters(day):
        if spans and spans[-1][0] == book:
            spans[-1][2] = ch
        else:
            spans.append([book, ch, ch])
    return ", ".join(f"{b} {a}" if a == z else f"{b} {a}-{z}" for b, a, z in spans)


def link(c, lang="E"):
    """Opens the chapter on jw.org. Format: book (2 digits), chapter (3), verse (3)."""
    return f"https://www.jw.org/finder?wtlocale={lang}&prefer=lang&bible={c[0]:02d}{c[2]:03d}001"


def day_number(start: date, on: date):
    """Plan day for a date, kept between 1 and 365."""
    return max(1, min(DAYS, (on - start).days + 1))


def day_date(start: date, day: int):
    return start + timedelta(days=day - 1)


def days_due(start: date, today: date):
    """How many plan days should be finished by the end of yesterday."""
    return max(0, min(DAYS, (today - start).days))
