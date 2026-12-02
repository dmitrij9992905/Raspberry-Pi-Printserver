package main

import (
	"bufio"
	"bytes"
	"encoding/binary"
	"fmt"
	"io"
	"net/http"
	"strings"
	"unicode/utf8"
)

type ippTextBody struct {
	io.Reader
	io.Closer
}

// Repair truncated UTF-8 names produced by some Android print clients. Only
// attributes are buffered; the document remains an untouched streaming reader.
func normalizeIPPText(r *http.Request) error {
	if r.Body == nil || !strings.HasPrefix(strings.ToLower(r.Header.Get("Content-Type")), "application/ipp") {
		return nil
	}
	original := r.Body
	input := bufio.NewReader(original)
	var output bytes.Buffer
	prefix := make([]byte, 8)
	if _, err := io.ReadFull(input, prefix); err != nil {
		return err
	}
	output.Write(prefix)
	consumed := 8
	isUTF8 := false
	for {
		tag, err := input.ReadByte()
		if err != nil {
			return err
		}
		consumed++
		if consumed > 256*1024 {
			return fmt.Errorf("IPP attributes exceed limit")
		}
		output.WriteByte(tag)
		if tag == 3 {
			break
		}
		if tag < 16 {
			continue
		}
		var nameLen uint16
		if err := binary.Read(input, binary.BigEndian, &nameLen); err != nil {
			return err
		}
		name := make([]byte, int(nameLen))
		if _, err := io.ReadFull(input, name); err != nil {
			return err
		}
		var valueLen uint16
		if err := binary.Read(input, binary.BigEndian, &valueLen); err != nil {
			return err
		}
		consumed += 4 + len(name) + int(valueLen)
		if consumed > 256*1024 {
			return fmt.Errorf("IPP attributes exceed limit")
		}
		value := make([]byte, int(valueLen))
		if _, err := io.ReadFull(input, value); err != nil {
			return err
		}
		if string(name) == "attributes-charset" {
			isUTF8 = strings.EqualFold(string(value), "utf-8")
		}
		if isUTF8 && (tag == 0x41 || tag == 0x42) && !utf8.Valid(value) {
			value = bytes.ToValidUTF8(value, nil)
		}
		binary.Write(&output, binary.BigEndian, nameLen)
		output.Write(name)
		binary.Write(&output, binary.BigEndian, uint16(len(value)))
		output.Write(value)
	}
	if r.ContentLength >= 0 {
		r.ContentLength += int64(output.Len() - consumed)
	}
	r.Header.Del("Content-Length")
	r.Body = &ippTextBody{Reader: io.MultiReader(bytes.NewReader(output.Bytes()), input), Closer: original}
	return nil
}
