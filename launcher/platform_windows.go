package main

import (
	"os"
	"path/filepath"

	"golang.org/x/sys/windows"
)

// powershellPath returns Windows PowerShell 5.1, the 64-bit one on 64-bit Windows, as RUN.cmd does.
func powershellPath() string {
	root := os.Getenv("SystemRoot")
	if root == "" {
		root = `C:\Windows`
	}
	// A 32-bit process is redirected from System32 to SysWOW64; Sysnative reaches the real System32.
	for _, dir := range []string{"Sysnative", "System32"} {
		p := filepath.Join(root, dir, `WindowsPowerShell\v1.0\powershell.exe`)
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return "powershell.exe"
}

// desktopDir is the user's real Desktop, which may be redirected to OneDrive or have a
// localized name ("Área de Trabalho" is only the display name; the folder is still Desktop).
func desktopDir() string {
	if p, err := windows.KnownFolderPath(windows.FOLDERID_Desktop, 0); err == nil && p != "" {
		return p
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return exeDir()
	}
	return filepath.Join(home, "Desktop")
}
