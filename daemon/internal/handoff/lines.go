package handoff

import (
	"bufio"
	"context"
	"errors"
	"io"
	"os"
)

// EachLine gives a saved file's lines, which can be very long. They are only good
// until the next one.
func EachLine(ctx context.Context, path string, do func(line []byte)) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	r := bufio.NewReaderSize(f, 1<<18)
	var long []byte
	for ctx.Err() == nil {
		part, err := r.ReadSlice('\n')
		if errors.Is(err, bufio.ErrBufferFull) {
			long = append(long, part...)
			continue
		}
		if len(long) > 0 {
			long = append(long, part...)
			part = long
		}
		do(part)
		long = long[:0]
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
	}
	return ctx.Err()
}
