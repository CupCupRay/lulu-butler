package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func main() {
	me, _ := os.Executable()
	dir := filepath.Join(filepath.Dir(me), "runtime")
	cmd := exec.Command(filepath.Join(dir, "pythonw.exe"), "-B", filepath.Join(dir, "lulu.py"))
	cmd.Dir = dir
	if len(os.Args) == 2 && os.Args[1] == "--smoke" {
		cmd.Args = append(cmd.Args, "--smoke")
		if err := cmd.Run(); err != nil {
			os.Exit(1)
		}
		return
	}
	if err := cmd.Start(); err != nil {
		msg, _ := syscall.UTF16PtrFromString("请先将整个 ZIP 解压，再双击 Lulu.exe。请保留旁边的 runtime 文件夹。")
		title, _ := syscall.UTF16PtrFromString("噜噜总管家")
		syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(msg)), uintptr(unsafe.Pointer(title)), 16)
		os.Exit(1)
	}
}
