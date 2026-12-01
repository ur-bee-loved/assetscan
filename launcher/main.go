// Command AssetScan is a one-file Windows launcher for the assetscan collector, for
// computers that the USB stick does not reach (remote workers). Collect.ps1 and
// AssetScanLib.ps1 are built into the .exe. It unpacks them to a temporary folder and
// runs them with Windows PowerShell the way RUN.cmd does: consent window, collection,
// results window. The temporary folder is removed afterwards.
//
// Unless the command line says otherwise, the data is kept in
// %LOCALAPPDATA%\AssetScan\assetscan-data and the run is also packed into a zip on the
// Desktop, which the user sends back. Any arguments are passed on to Collect.ps1.
//
// Build with build.sh, which copies the scripts in from usb/assetscan first.
package main

import (
	"bufio"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
)

//go:embed assetscan/*.ps1
var scripts embed.FS

func main() {
	os.Exit(run(os.Args[1:]))
}

func run(userArgs []string) int {
	// Ctrl+C also reaches PowerShell, which stops; wait for it so the temp folder is removed.
	signal.Notify(make(chan os.Signal, 1), os.Interrupt)

	tmp, err := os.MkdirTemp("", "assetscan-")
	if err != nil {
		return fail(fmt.Errorf("cannot create a temporary folder: %w", err))
	}
	defer os.RemoveAll(tmp)

	script, err := unpack(scripts, tmp)
	if err != nil {
		return fail(fmt.Errorf("cannot unpack the scripts: %w", err))
	}

	ps := powershellPath()
	cmd := exec.Command(ps, collectArgs(script, userArgs, defaultDataDir(), desktopDir())...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stdout, os.Stderr
	err = cmd.Run()
	var exitErr *exec.ExitError
	switch {
	case err == nil:
		return 0
	case errors.As(err, &exitErr):
		return fail(fmt.Errorf("PowerShell ended with code %d", exitErr.ExitCode()))
	default:
		return fail(fmt.Errorf("cannot start %s: %w", ps, err))
	}
}

// unpack writes the embedded scripts to <dir>\assetscan and returns the path of Collect.ps1.
func unpack(src fs.FS, dir string) (string, error) {
	out := filepath.Join(dir, "assetscan")
	if err := os.Mkdir(out, 0o700); err != nil {
		return "", err
	}
	entries, err := fs.ReadDir(src, "assetscan")
	if err != nil {
		return "", err
	}
	for _, e := range entries {
		data, err := fs.ReadFile(src, "assetscan/"+e.Name())
		if err != nil {
			return "", err
		}
		if err := os.WriteFile(filepath.Join(out, e.Name()), data, 0o600); err != nil {
			return "", err
		}
	}
	script := filepath.Join(out, "Collect.ps1")
	if _, err := os.Stat(script); err != nil {
		return "", err
	}
	return script, nil
}

// collectArgs builds the PowerShell command line. -DataDir and -ZipDir get the launcher's
// defaults only when the user did not pass them; PowerShell rejects a parameter given twice.
func collectArgs(script string, userArgs []string, dataDir, zipDir string) []string {
	args := []string{"-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script}
	if dataDir != "" && !hasParam(userArgs, "DataDir") {
		args = append(args, "-DataDir", dataDir)
	}
	if zipDir != "" && !hasParam(userArgs, "ZipDir") {
		args = append(args, "-ZipDir", zipDir)
	}
	return append(args, userArgs...)
}

// hasParam reports whether args contain the PowerShell parameter name, written as
// -Name or -Name:value, in any letter case.
func hasParam(args []string, name string) bool {
	for _, a := range args {
		if !strings.HasPrefix(a, "-") {
			continue
		}
		flag, _, _ := strings.Cut(a[1:], ":")
		if strings.EqualFold(flag, name) {
			return true
		}
	}
	return false
}

// defaultDataDir is %LOCALAPPDATA%\AssetScan\assetscan-data: always writable, and it keeps
// earlier runs of this computer, as the stick does.
func defaultDataDir() string {
	base, err := os.UserCacheDir()
	if err != nil {
		base = exeDir()
	}
	return filepath.Join(base, "AssetScan", "assetscan-data")
}

func exeDir() string {
	exe, err := os.Executable()
	if err != nil {
		return "."
	}
	return filepath.Dir(exe)
}

// fail prints what went wrong and keeps the console open, as RUN.cmd does with pause.
func fail(err error) int {
	fmt.Fprintln(os.Stderr)
	fmt.Fprintf(os.Stderr, "FAILED: %v\n", err)
	fmt.Fprintln(os.Stderr, "A coleta não terminou. Envie uma foto ou captura desta janela para a equipe de TI.")
	fmt.Fprintln(os.Stderr, "Pressione Enter para fechar.")
	_, _ = bufio.NewReader(os.Stdin).ReadString('\n')
	return 1
}
