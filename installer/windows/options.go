package main

import (
	"flag"
	"os"
	"runtime"
	"strings"
)

const (
	appName               = "Star Party"
	defaultBase           = "https://app.polaroystarparty.com"
	defaultGitHubManifest = "https://github.com/lrldlum/star-party/releases/latest/download/latest.json"
	userAgent             = "StarPartyWebSetup/1.0"
	publisherName         = "Polaroy Technologies LLC"
	copyrightNotice       = "© 2026 Polaroy Technologies LLC"
	publisherWebsite      = "https://polaroytech.com"
	publisherContact      = "info@polaroytech.com"
	aboutFooter           = copyrightNotice + "  ·  " + publisherWebsite + "  ·  " + publisherContact
)

type options struct {
	channel         string
	url             string
	silent          bool
	launch          bool
	installDir      string
	platformID      string
	timeoutSec      float64
	retries         int
	fallbackGitHub  bool
	cacheDir        string
}

func parseArgs(args []string) (options, error) {
	fs := flag.NewFlagSet("StarPartyWebSetup", flag.ContinueOnError)
	channel := fs.String("channel", envOr("STARPARTY_CHANNEL", "stable"), "release channel")
	url := fs.String("url", "", "manifest URL (skips production defaults)")
	silent := fs.Bool("silent", false, "no UI; exit code reports success")
	noLaunch := fs.Bool("no-launch", false, "install without launching Star Party")
	installDir := fs.String("install-dir", "", "override install directory")
	platformID := fs.String("platform", "", "override platform id, e.g. windows-amd64")
	timeout := fs.Float64("timeout", 30, "HTTP timeout in seconds")
	retries := fs.Int("retries", 3, "retry count for network errors")
	noGitHub := fs.Bool("no-github-fallback", false, "do not fall back to GitHub Releases")
	cacheDir := fs.String("cache-dir", "", "directory for downloaded payload")
	if err := fs.Parse(args); err != nil {
		return options{}, err
	}
	return options{
		channel:        strings.TrimSpace(*channel),
		url:            strings.TrimSpace(*url),
		silent:         *silent,
		launch:         !*noLaunch,
		installDir:     strings.TrimSpace(*installDir),
		platformID:     strings.TrimSpace(*platformID),
		timeoutSec:     *timeout,
		retries:        *retries,
		fallbackGitHub: !*noGitHub,
		cacheDir:       strings.TrimSpace(*cacheDir),
	}, nil
}

func envOr(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func detectPlatformID(override string) string {
	if override != "" {
		return override
	}
	switch runtime.GOOS {
	case "windows":
		return "windows-amd64"
	case "darwin":
		if runtime.GOARCH == "arm64" {
			return "macos-arm64"
		}
		return "macos-x64"
	default:
		if runtime.GOARCH == "arm64" {
			return "linux-arm64"
		}
		return "linux-amd64"
	}
}
