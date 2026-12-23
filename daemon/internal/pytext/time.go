package pytext

import "time"

// isoTimes are the shapes datetime.isoformat writes, and the ones a hand might.
// A time with no zone is UTC. Go reads a fraction after the seconds unasked.
var isoTimes = []string{"2006-01-02T15:04:05Z07:00", "2006-01-02T15:04:05", "2006-01-02 15:04:05Z07:00",
	"2006-01-02 15:04:05", "2006-01-02T15:04", "2006-01-02"}

// ParseTime is the time in a value of a JSON file, as datetime.isoformat writes one.
func ParseTime(v any) (time.Time, bool) {
	s, _ := v.(string)
	for _, layout := range isoTimes {
		if t, err := time.Parse(layout, s); err == nil {
			return t, true
		}
	}
	return time.Time{}, false
}

// FormatTime is datetime.isoformat() for a time in UTC.
func FormatTime(t time.Time) string {
	t = t.UTC().Truncate(time.Microsecond)
	if t.Nanosecond() == 0 {
		return t.Format("2006-01-02T15:04:05") + "+00:00"
	}
	return t.Format("2006-01-02T15:04:05.000000") + "+00:00"
}
