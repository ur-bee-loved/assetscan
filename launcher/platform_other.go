//go:build !windows

package main

import (
	"os"
	"path/filepath"
)

// Outside Windows the launcher only exists for development and tests: it runs pwsh.
func powershellPath() string { return "pwsh" }

func desktopDir() string {
	home, err := os.UserHomeDir()
	if err != nil {
		return exeDir()
	}
	return filepath.Join(home, "Desktop")
}
