//go:build windows

package main

import (
	"fmt"
	"os"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

type ui struct {
	silent bool
	opts   options
	hwnd   syscall.Handle
	badge  syscall.Handle
	status syscall.Handle
	detail syscall.Handle
	bar    syscall.Handle
	footer syscall.Handle
	mu     sync.Mutex
	failed string
}

var (
	user32               = syscall.NewLazyDLL("user32.dll")
	kernel32             = syscall.NewLazyDLL("kernel32.dll")
	comctl32             = syscall.NewLazyDLL("comctl32.dll")
	gdi32                = syscall.NewLazyDLL("gdi32.dll")
	procRegisterClassEx  = user32.NewProc("RegisterClassExW")
	procCreateWindowEx   = user32.NewProc("CreateWindowExW")
	procDefWindowProc    = user32.NewProc("DefWindowProcW")
	procShowWindow       = user32.NewProc("ShowWindow")
	procUpdateWindow     = user32.NewProc("UpdateWindow")
	procGetMessage       = user32.NewProc("GetMessageW")
	procTranslateMessage = user32.NewProc("TranslateMessage")
	procDispatchMessage  = user32.NewProc("DispatchMessageW")
	procPostQuitMessage  = user32.NewProc("PostQuitMessage")
	procSendMessage      = user32.NewProc("SendMessageW")
	procSetWindowText    = user32.NewProc("SetWindowTextW")
	procDestroyWindow    = user32.NewProc("DestroyWindow")
	procLoadIcon         = user32.NewProc("LoadIconW")
	procLoadImage        = user32.NewProc("LoadImageW")
	procGetModuleHandle  = kernel32.NewProc("GetModuleHandleW")
	procInitCommon       = comctl32.NewProc("InitCommonControlsEx")
	procGetStockObject   = gdi32.NewProc("GetStockObject")
	currentUI            *ui
)

const (
	wsOverlappedWindow = 0x00CF0000
	wsVisible          = 0x10000000
	wsChild            = 0x40000000
	wsBorder           = 0x00800000
	cwUseDefault       = 0x80000000
	swShow             = 5
	wmDestroy          = 0x0002
	wmClose            = 0x0010
	wmSetFont          = 0x0030
	wmSetIcon          = 0x0080
	pbmSetRange32      = 0x0406
	pbmSetPos          = 0x0402
	stmSetIcon         = 0x0170
	idiApplication     = 32512
	imageIcon          = 1
	lrDefaultColor     = 0x0000
	iconSmall          = 0
	iconBig            = 1
	ssIcon             = 0x00000003
	defaultGuiFont     = 17
	colorWindow        = 5
	// rsrc embeds the first icon group as resource ID 1.
	embeddedIconID = 1
)

type wndClassEx struct {
	size       uint32
	style      uint32
	wndProc    uintptr
	clsExtra   int32
	wndExtra   int32
	instance   syscall.Handle
	icon       syscall.Handle
	cursor     syscall.Handle
	background syscall.Handle
	menuName   *uint16
	className  *uint16
	iconSm     syscall.Handle
}

type point struct{ x, y int32 }
type msg struct {
	hwnd    syscall.Handle
	message uint32
	wParam  uintptr
	lParam  uintptr
	time    uint32
	pt      point
}

type initCommonControlsEx struct {
	size uint32
	icc  uint32
}

func newUI(opts options) *ui {
	u := &ui{silent: opts.silent, opts: opts}
	if opts.silent {
		return u
	}
	currentUI = u
	go u.loop()
	for i := 0; i < 50 && u.hwnd == 0; i++ {
		time.Sleep(20 * time.Millisecond)
	}
	return u
}

func (u *ui) loop() {
	icc := initCommonControlsEx{size: 8, icc: 0x20}
	procInitCommon.Call(uintptr(unsafe.Pointer(&icc)))
	instance, _, _ := procGetModuleHandle.Call(0)
	className, _ := syscall.UTF16PtrFromString("StarPartyWebSetup")
	icon := loadEmbeddedIcon(instance, 32)
	iconSm := loadEmbeddedIcon(instance, 16)
	bg, _, _ := procGetStockObject.Call(uintptr(colorWindow))
	wc := wndClassEx{
		size:       uint32(unsafe.Sizeof(wndClassEx{})),
		wndProc:    syscall.NewCallback(wndProc),
		instance:   syscall.Handle(instance),
		icon:       syscall.Handle(icon),
		background: syscall.Handle(bg + 1),
		className:  className,
		iconSm:     syscall.Handle(iconSm),
	}
	procRegisterClassEx.Call(uintptr(unsafe.Pointer(&wc)))
	title, _ := syscall.UTF16PtrFromString("Star Party Setup")
	hwnd, _, _ := procCreateWindowEx.Call(
		0,
		uintptr(unsafe.Pointer(className)),
		uintptr(unsafe.Pointer(title)),
		uintptr(wsOverlappedWindow&^0x00040000&^0x00010000), // no maximize/minimize resize
		uintptr(cwUseDefault), uintptr(cwUseDefault),
		540, 270,
		0, 0, instance, 0,
	)
	u.hwnd = syscall.Handle(hwnd)
	if icon != 0 {
		procSendMessage.Call(uintptr(u.hwnd), wmSetIcon, iconBig, icon)
	}
	if iconSm != 0 {
		procSendMessage.Call(uintptr(u.hwnd), wmSetIcon, iconSmall, iconSm)
	}
	statusClass, _ := syscall.UTF16PtrFromString("STATIC")
	badge, _, _ := procCreateWindowEx.Call(
		0,
		uintptr(unsafe.Pointer(statusClass)),
		0,
		uintptr(wsChild|wsVisible|ssIcon),
		20, 18, 32, 32,
		uintptr(u.hwnd), 0, instance, 0,
	)
	u.badge = syscall.Handle(badge)
	if icon != 0 && u.badge != 0 {
		procSendMessage.Call(uintptr(u.badge), stmSetIcon, icon, 0)
	}
	u.status = createChild(statusClass, "Connecting…", 64, 20, 440, 24, u.hwnd)
	u.detail = createChild(statusClass, "", 64, 50, 440, 24, u.hwnd)
	barClass, _ := syscall.UTF16PtrFromString("msctls_progress32")
	bar, _, _ := procCreateWindowEx.Call(
		0,
		uintptr(unsafe.Pointer(barClass)),
		0,
		uintptr(wsChild|wsVisible),
		20, 100, 490, 22,
		uintptr(u.hwnd), 0, instance, 0,
	)
	u.bar = syscall.Handle(bar)
	procSendMessage.Call(uintptr(u.bar), pbmSetRange32, 0, 1000)
	u.footer = createChild(statusClass, aboutFooter, 20, 140, 490, 36, u.hwnd)
	font, _, _ := procGetStockObject.Call(defaultGuiFont)
	procSendMessage.Call(uintptr(u.status), wmSetFont, font, 1)
	procSendMessage.Call(uintptr(u.detail), wmSetFont, font, 1)
	procSendMessage.Call(uintptr(u.footer), wmSetFont, font, 1)
	procShowWindow.Call(uintptr(u.hwnd), swShow)
	procUpdateWindow.Call(uintptr(u.hwnd))
	var m msg
	for {
		ret, _, _ := procGetMessage.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(ret) <= 0 {
			break
		}
		procTranslateMessage.Call(uintptr(unsafe.Pointer(&m)))
		procDispatchMessage.Call(uintptr(unsafe.Pointer(&m)))
	}
}

func createChild(class *uint16, text string, x, y, w, h int, parent syscall.Handle) syscall.Handle {
	instance, _, _ := procGetModuleHandle.Call(0)
	label, _ := syscall.UTF16PtrFromString(text)
	hwnd, _, _ := procCreateWindowEx.Call(
		0,
		uintptr(unsafe.Pointer(class)),
		uintptr(unsafe.Pointer(label)),
		uintptr(wsChild|wsVisible),
		uintptr(x), uintptr(y), uintptr(w), uintptr(h),
		uintptr(parent), 0, instance, 0,
	)
	return syscall.Handle(hwnd)
}

func wndProc(hwnd syscall.Handle, msg uint32, wParam, lParam uintptr) uintptr {
	switch msg {
	case wmClose, wmDestroy:
		procPostQuitMessage.Call(0)
		return 0
	}
	ret, _, _ := procDefWindowProc.Call(uintptr(hwnd), uintptr(msg), wParam, lParam)
	return ret
}

func (u *ui) report(p progress) {
	if u.silent {
		return
	}
	u.mu.Lock()
	defer u.mu.Unlock()
	if u.status != 0 {
		setText(u.status, p.Message)
	}
	detail := ""
	if p.Stage == "download" && p.BytesTotal > 0 {
		detail = fmt.Sprintf("%.1f / %.1f MB    %.1f MB/s",
			float64(p.BytesDone)/(1024*1024),
			float64(p.BytesTotal)/(1024*1024),
			p.MBps,
		)
		if u.bar != 0 {
			pos := int(float64(p.BytesDone) / float64(p.BytesTotal) * 1000)
			procSendMessage.Call(uintptr(u.bar), pbmSetPos, uintptr(pos), 0)
		}
	} else if p.Version != "" {
		detail = "Version " + p.Version
	}
	if u.detail != 0 {
		setText(u.detail, detail)
	}
}

func (u *ui) fail(message string) {
	u.failed = message
	if u.silent {
		return
	}
	u.report(progress{Stage: "error", Message: message})
	fmt.Fprintln(os.Stderr, message)
}

func (u *ui) done() {
	if u.silent {
		return
	}
	if u.bar != 0 {
		procSendMessage.Call(uintptr(u.bar), pbmSetPos, 1000, 0)
	}
}

func (u *ui) close() {
	if u.hwnd != 0 {
		procDestroyWindow.Call(uintptr(u.hwnd))
	}
}

func setText(hwnd syscall.Handle, text string) {
	ptr, _ := syscall.UTF16PtrFromString(text)
	procSetWindowText.Call(uintptr(hwnd), uintptr(unsafe.Pointer(ptr)))
}

func loadEmbeddedIcon(instance uintptr, size int) uintptr {
	handle, _, _ := procLoadImage.Call(
		instance,
		uintptr(embeddedIconID),
		imageIcon,
		uintptr(size),
		uintptr(size),
		lrDefaultColor,
	)
	if handle != 0 {
		return handle
	}
	fallback, _, _ := procLoadIcon.Call(instance, uintptr(embeddedIconID))
	return fallback
}
