package main

import (
	"bytes"
	"encoding/binary"
	"io"
	"net/http"
	"testing"
)

func ippAttr(tag byte, name string, value []byte) []byte {
	var b bytes.Buffer
	b.WriteByte(tag)
	binary.Write(&b, binary.BigEndian, uint16(len(name)))
	b.WriteString(name)
	binary.Write(&b, binary.BigEndian, uint16(len(value)))
	b.Write(value)
	return b.Bytes()
}
func TestAndroidTruncatedName(t *testing.T) {
	header := []byte{2, 0, 0, 4, 0, 0, 0, 1, 1}
	header = append(header, ippAttr(0x47, "attributes-charset", []byte("utf-8"))...)
	header = append(header, ippAttr(0x42, "job-name", []byte{'t', 'e', 's', 't', 0xd0})...)
	header = append(header, 3)
	document := bytes.Repeat([]byte{0xd0, 0xff, 0, 3}, 10000)
	source := append(append([]byte{}, header...), document...)
	r, _ := http.NewRequest("POST", "http://localhost/ipp/print", bytes.NewReader(source))
	r.Header.Set("Content-Type", "application/ipp")
	if err := normalizeIPPText(r); err != nil {
		t.Fatal(err)
	}
	actual, _ := io.ReadAll(r.Body)
	want := []byte{2, 0, 0, 4, 0, 0, 0, 1, 1}
	want = append(want, ippAttr(0x47, "attributes-charset", []byte("utf-8"))...)
	want = append(want, ippAttr(0x42, "job-name", []byte("test"))...)
	want = append(want, 3)
	want = append(want, document...)
	if !bytes.Equal(actual, want) || r.ContentLength != int64(len(want)) {
		t.Fatal("name was not repaired or document changed")
	}
}
func TestValidIPPUnchanged(t *testing.T) {
	data := []byte{1, 1, 0, 2, 0, 0, 0, 7, 1}
	data = append(data, ippAttr(0x47, "attributes-charset", []byte("utf-8"))...)
	data = append(data, ippAttr(0x42, "job-name", []byte("valid title"))...)
	data = append(data, 3, 1, 2, 3, 4)
	r, _ := http.NewRequest("POST", "http://localhost/ipp/print", bytes.NewReader(data))
	r.Header.Set("Content-Type", "application/ipp")
	if err := normalizeIPPText(r); err != nil {
		t.Fatal(err)
	}
	actual, _ := io.ReadAll(r.Body)
	if !bytes.Equal(actual, data) {
		t.Fatal("valid request changed")
	}
}
