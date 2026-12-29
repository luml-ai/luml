"""Metric definitions of experiment schema revision 3, shared by its migration and the
metric store.

They are part of the stored format, which published snapshots and released readers rely
on: changing one needs a new schema revision and migration, never an edit here.
"""

BUCKET_MIN_LEVEL = 3
BUCKET_MAX_LEVEL = 12

NUMERIC_SQL = "typeof({0}) IN ('real', 'integer')"
# Summable values: far enough below the double maximum that no sum can overflow.
SUMMABLE_SQL = "typeof({0}) IN ('real', 'integer') AND {0} BETWEEN -1e290 AND 1e290"

# Fractional seconds are cut to milliseconds as text: SQLite's date functions round
# them, which would move 00:00:00.9996 to the next second.
_FRACTION = "substr(d.logged_at, 21)"
_SUFFIX = f"ltrim({_FRACTION}, '0123456789')"
_FRACTION_DIGITS = f"substr({_FRACTION}, 1, length({_FRACTION}) - length({_SUFFIX}))"
LEGACY_LOGGED_MS_SQL = f"""
    CASE
        WHEN typeof(d.logged_at) <> 'text' THEN NULL
        WHEN substr(d.logged_at, 20, 1) <> '.' THEN
            CAST(strftime('%s', d.logged_at) AS INTEGER) * 1000
        ELSE
            CAST(strftime('%s', substr(d.logged_at, 1, 19) || {_SUFFIX}) AS INTEGER)
            * 1000
            + CAST(substr({_FRACTION_DIGITS} || '000', 1, 3) AS INTEGER)
    END
"""
