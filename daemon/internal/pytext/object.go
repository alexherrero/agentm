package pytext

import (
	"bytes"
	"encoding/json"
	"errors"
	"slices"
	"strconv"
	"strings"
	"unicode/utf8"
)

// Object is a JSON object whose keys keep their order, as a Python dict's do.
type Object struct {
	Keys   []string
	Values map[string]any
}

// Set gives k a value: in its place when it is there, else at the end.
func (o *Object) Set(k string, v any) {
	if o.Values == nil {
		o.Values = map[string]any{}
	}
	if _, held := o.Values[k]; !held {
		o.Keys = append(o.Keys, k)
	}
	o.Values[k] = v
}

// Delete takes k out, if it is there.
func (o *Object) Delete(k string) {
	o.Keys = slices.DeleteFunc(o.Keys, func(held string) bool { return held == k })
	delete(o.Values, k)
}

// LoadsInOrder is json.loads for text that Dumps will write again as Python
// would: an object is an *Object, and a number is what Python made of it.
func LoadsInOrder(data []byte) (any, error) {
	if !utf8.Valid(data) {
		return nil, ErrNotUTF8
	}
	if !json.Valid(data) {
		return nil, errors.New("not JSON")
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	return inOrder(d)
}

func inOrder(d *json.Decoder) (any, error) {
	t, err := d.Token()
	if err != nil {
		return nil, err
	}
	switch t {
	case json.Delim('{'):
		o := &Object{}
		for d.More() {
			k, err := d.Token()
			if err != nil {
				return nil, err
			}
			v, err := inOrder(d)
			if err != nil {
				return nil, err
			}
			o.Set(k.(string), v)
		}
		_, err := d.Token()
		return o, err
	case json.Delim('['):
		list := []any{}
		for d.More() {
			v, err := inOrder(d)
			if err != nil {
				return nil, err
			}
			list = append(list, v)
		}
		_, err := d.Token()
		return list, err
	}
	if n, ok := t.(json.Number); ok {
		if strings.ContainsAny(n.String(), ".eE") {
			return strconv.ParseFloat(n.String(), 64)
		}
		if n == "-0" {
			n = "0"
		}
		return n, nil
	}
	return t, nil
}
