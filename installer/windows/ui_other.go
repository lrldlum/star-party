//go:build !windows

package main

import (
	"fmt"
	"os"
)

type ui struct {
	silent bool
}

func newUI(opts options) *ui {
	if !opts.silent {
		fmt.Println(appName + " Setup")
		fmt.Println("Publisher: " + publisherName)
		fmt.Println(aboutFooter)
	}
	return &ui{silent: opts.silent}
}

func (u *ui) report(p progress) {
	if u.silent {
		return
	}
	if p.Stage == "download" && p.BytesTotal > 0 {
		pct := int(float64(p.BytesDone) / float64(p.BytesTotal) * 100)
		fmt.Fprintf(os.Stdout, "\r%s: %3d%%  %.1f/%.1f MB  %.1f MB/s",
			p.Message, pct,
			float64(p.BytesDone)/(1024*1024),
			float64(p.BytesTotal)/(1024*1024),
			p.MBps,
		)
		if p.BytesDone >= p.BytesTotal {
			fmt.Fprintln(os.Stdout)
		}
		return
	}
	fmt.Fprintln(os.Stdout, p.Message)
}

func (u *ui) fail(message string) {
	if !u.silent {
		fmt.Fprintln(os.Stderr, message)
	}
}

func (u *ui) done() {}

func (u *ui) close() {}
