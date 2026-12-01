package main

import (
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"testing/fstest"
)

func TestHasParam(t *testing.T) {
	cases := []struct {
		args []string
		want bool
	}{
		{nil, false},
		{[]string{"-DataDir", `D:\x`}, true},
		{[]string{"-datadir", `D:\x`}, true},
		{[]string{`-DataDir:D:\x`}, true},
		{[]string{"-AssetId", "-DataDirX"}, false},
		{[]string{"DataDir"}, false},
		{[]string{"-NoResultDialog", "-ZipDir", "z"}, false},
	}
	for _, c := range cases {
		if got := hasParam(c.args, "DataDir"); got != c.want {
			t.Errorf("hasParam(%q) = %v, want %v", c.args, got, c.want)
		}
	}
}

func TestCollectArgsDefaults(t *testing.T) {
	got := collectArgs("C.ps1", []string{"-AssetId", "PAT 1"}, "data", "desk")
	want := []string{"-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "C.ps1", "-DataDir", "data", "-ZipDir", "desk", "-AssetId", "PAT 1"}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got %q\nwant %q", got, want)
	}
}

func TestCollectArgsUserOverrides(t *testing.T) {
	got := collectArgs("C.ps1", []string{"-DataDir", "mine", "-zipdir:z"}, "data", "desk")
	want := []string{"-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "C.ps1", "-DataDir", "mine", "-zipdir:z"}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got %q\nwant %q", got, want)
	}
}

func TestUnpack(t *testing.T) {
	src := fstest.MapFS{
		"assetscan/Collect.ps1":      {Data: []byte("collect")},
		"assetscan/AssetScanLib.ps1": {Data: []byte("lib")},
	}
	dir := t.TempDir()
	script, err := unpack(src, dir)
	if err != nil {
		t.Fatal(err)
	}
	if script != filepath.Join(dir, "assetscan", "Collect.ps1") {
		t.Errorf("script = %s", script)
	}
	lib, err := os.ReadFile(filepath.Join(dir, "assetscan", "AssetScanLib.ps1"))
	if err != nil || string(lib) != "lib" {
		t.Errorf("lib = %q, %v", lib, err)
	}
}

func TestUnpackMissingCollect(t *testing.T) {
	src := fstest.MapFS{"assetscan/AssetScanLib.ps1": {Data: []byte("lib")}}
	if _, err := unpack(src, t.TempDir()); err == nil {
		t.Error("expected an error when Collect.ps1 is missing")
	}
}

// The real embedded scripts: build.sh must have copied both in.
func TestEmbeddedScripts(t *testing.T) {
	for _, name := range []string{"Collect.ps1", "AssetScanLib.ps1"} {
		data, err := scripts.ReadFile("assetscan/" + name)
		if err != nil || len(data) == 0 {
			t.Errorf("%s not embedded: %v", name, err)
		}
	}
}
