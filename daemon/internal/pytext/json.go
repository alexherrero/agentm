package pytext

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"sort"
	"strconv"
	"strings"
)

// Loads is json.loads: one value and nothing after it, with every number kept
// as it was written, so a file read and written again does not change them.
func Loads(data []byte) (any, error) {
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	var v any
	if err := d.Decode(&v); err != nil {
		return nil, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, errors.New("more than one JSON value")
	}
	return v, nil
}

// DumpsText is json.dumps(v, ensure_ascii=False) for one value on one line. An
// object's keys come out sorted, since Loads does not keep their order.
func DumpsText(v any) string {
	var b strings.Builder
	dump(&b, v, 0, 0, QuoteText)
	return b.String()
}

// Dumps is json.dumps(v, sort_keys=True), with indent=indent when it is above
// 0: ASCII only, ", " and ": " between things on one line. It takes what Loads
// returns, and bool, int and float64. An *Object is written in its own order.
func Dumps(v any, indent int) string {
	var b strings.Builder
	dump(&b, v, indent, 0, Quote)
	return b.String()
}

func dump(b *strings.Builder, v any, indent, depth int, quote func(string) string) {
	open := func(c byte, n int) {
		b.WriteByte(c)
		if indent > 0 && n > 0 {
			b.WriteString("\n" + strings.Repeat(" ", indent*(depth+1)))
		}
	}
	next := func() {
		if indent > 0 {
			b.WriteString(",\n" + strings.Repeat(" ", indent*(depth+1)))
		} else {
			b.WriteString(", ")
		}
	}
	shut := func(c byte, n int) {
		if indent > 0 && n > 0 {
			b.WriteString("\n" + strings.Repeat(" ", indent*depth))
		}
		b.WriteByte(c)
	}
	switch t := v.(type) {
	case nil:
		b.WriteString("null")
	case bool:
		b.WriteString(strconv.FormatBool(t))
	case int:
		b.WriteString(strconv.Itoa(t))
	case float64:
		b.WriteString(Float(t))
	case json.Number:
		b.WriteString(t.String())
	case string:
		b.WriteString(quote(t))
	case []any:
		open('[', len(t))
		for i, e := range t {
			if i > 0 {
				next()
			}
			dump(b, e, indent, depth+1, quote)
		}
		shut(']', len(t))
	case map[string]any:
		keys := make([]string, 0, len(t))
		for k := range t {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		dump(b, &Object{keys, t}, indent, depth, quote)
	case *Object:
		open('{', len(t.Keys))
		for i, k := range t.Keys {
			if i > 0 {
				next()
			}
			b.WriteString(quote(k) + ": ")
			dump(b, t.Values[k], indent, depth+1, quote)
		}
		shut('}', len(t.Keys))
	default:
		panic(fmt.Sprintf("pytext.Dumps: a %T is not a JSON value", v))
	}
}

// Float is repr(f): the shortest digits that read back as f, always with a
// point or an exponent, so Python reads a float and not an int.
func Float(f float64) string {
	if a := math.Abs(f); a != 0 && (a < 1e-4 || a >= 1e16) {
		return strconv.FormatFloat(f, 'e', -1, 64)
	}
	s := strconv.FormatFloat(f, 'f', -1, 64)
	if !strings.Contains(s, ".") {
		s += ".0"
	}
	return s
}

// Quote is json.dumps(s): ASCII only, a character past the first plane as its
// two surrogates.
func Quote(s string) string { return quote(s, true) }

// QuoteText is json.dumps(s, ensure_ascii=False).
func QuoteText(s string) string { return quote(s, false) }

func quote(s string, ascii bool) string {
	var b strings.Builder
	b.WriteByte('"')
	for _, r := range s {
		switch r {
		case '"':
			b.WriteString(`\"`)
		case '\\':
			b.WriteString(`\\`)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		case '\b':
			b.WriteString(`\b`)
		case '\f':
			b.WriteString(`\f`)
		default:
			switch {
			case r < 0x20, ascii && r >= 0x7f && r < 0x10000:
				fmt.Fprintf(&b, `\u%04x`, r)
			case !ascii || r < 0x7f:
				b.WriteRune(r)
			default:
				r -= 0x10000
				fmt.Fprintf(&b, `\u%04x\u%04x`, 0xd800+(r>>10), 0xdc00+(r&0x3ff))
			}
		}
	}
	b.WriteByte('"')
	return b.String()
}
