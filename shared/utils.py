from datetime import datetime, timezone
import arrow

def get_current_datetime_iso8601():
    # Stored dates have no offset, only the Z added below.
    current_utc_time = datetime.now(timezone.utc).replace(tzinfo=None)
    iso_format_utc_time = current_utc_time.isoformat() + "Z"
    return iso_format_utc_time

def humanize(dt):
    try:
        return arrow.get(dt).humanize()
    except arrow.parser.ParserError:
        return dt
