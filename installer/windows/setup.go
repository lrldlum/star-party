package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

type setupError struct {
	msg       string
	retryable bool
}

func (e setupError) Error() string { return e.msg }

type progress struct {
	Stage      string
	Message    string
	Version    string
	BytesDone  int64
	BytesTotal int64
	MBps       float64
}

type progressFn func(progress)

type payload struct {
	Version    string
	Channel    string
	PlatformID string
	URL        string
	SHA256     string
	Size       int64
	Filename   string
	Kind       string
}

type manifestFile struct {
	Version   string                       `json:"version"`
	Channel   string                       `json:"channel"`
	Platforms map[string]manifestPlatform  `json:"platforms"`
	Artifacts map[string]manifestPlatform  `json:"artifacts"`
}

type manifestPlatform struct {
	URL      string `json:"url"`
	SHA256   string `json:"sha256"`
	Size     int64  `json:"size"`
	Filename string `json:"filename"`
	Kind     string `json:"kind"`
}

func run(opts options) int {
	ui := newUI(opts)
	defer ui.close()
	err := runSetup(opts, ui.report)
	if err != nil {
		ui.fail(err.Error())
		if opts.silent {
			fmt.Fprintln(os.Stderr, err.Error())
		}
		return 2
	}
	ui.done()
	return 0
}

func runSetup(opts options, report progressFn) error {
	cache := opts.cacheDir
	cleanupCache := false
	if cache == "" {
		dir, err := os.MkdirTemp("", "starparty-websetup-")
		if err != nil {
			return setupError{msg: "Could not create a temporary folder for the download."}
		}
		cache = dir
		cleanupCache = true
	} else if err := os.MkdirAll(cache, 0o755); err != nil {
		return setupError{msg: "Could not create the download cache folder."}
	}
	if cleanupCache {
		defer os.RemoveAll(cache)
	}

	pl, err := fetchManifest(opts, report)
	if err != nil {
		return err
	}
	payloadPath, err := containedCachePath(cache, pl.Filename)
	if err != nil {
		return err
	}
	defer os.Remove(payloadPath)
	defer os.Remove(payloadPath + ".partial")
	if err := downloadPayload(pl, payloadPath, opts, report); err != nil {
		return err
	}
	installDir, err := installPayload(pl, payloadPath, opts, report)
	if err != nil {
		return err
	}
	if opts.launch && !opts.silent {
		if err := launchApp(installDir, pl.PlatformID, report); err != nil {
			return err
		}
	}
	if report != nil {
		report(progress{Stage: "done", Message: fmt.Sprintf("%s %s is ready.", appName, pl.Version), Version: pl.Version})
	}
	return nil
}

func manifestURLs(opts options) []string {
	if opts.url != "" {
		return []string{opts.url}
	}
	if env := strings.TrimSpace(os.Getenv("STARPARTY_MANIFEST_URL")); env != "" {
		return []string{env}
	}
	base := strings.TrimRight(envOr("STARPARTY_DOWNLOAD_BASE", defaultBase), "/")
	channel := opts.channel
	if channel == "" {
		channel = "stable"
	}
	primary := base + "/downloads/latest.json"
	if channel != "stable" {
		primary = base + "/downloads/" + channel + "/latest.json"
	}
	urls := []string{primary}
	if opts.fallbackGitHub {
		github := envOr("STARPARTY_GITHUB_MANIFEST", defaultGitHubManifest)
		if github != "" && github != primary {
			urls = append(urls, github)
		}
	}
	return urls
}

func fetchManifest(opts options, report progressFn) (payload, error) {
	platformID := detectPlatformID(opts.platformID)
	var last error
	for _, manifestURL := range manifestURLs(opts) {
		if report != nil {
			report(progress{Stage: "connect", Message: "Connecting to " + manifestURL})
		}
		attempts := opts.retries
		if attempts < 1 {
			attempts = 1
		}
		for attempt := 1; attempt <= attempts; attempt++ {
			body, err := httpGetBytes(manifestURL, opts.timeoutSec, nil, "", report)
			if err != nil {
				last = err
				if se, ok := err.(setupError); ok && se.retryable && attempt < attempts {
					time.Sleep(backoff(attempt))
					continue
				}
				break
			}
			pl, err := parseManifest(body, platformID, opts.channel)
			if err != nil {
				last = err
				break
			}
			resolved, resolveErr := resolveURL(manifestURL, pl.URL)
			if resolveErr != nil {
				last = resolveErr
				break
			}
			pl.URL = resolved
			return pl, nil
		}
	}
	if last == nil {
		return payload{}, setupError{msg: "No download manifest URL is configured."}
	}
	return payload{}, last
}

func parseManifest(data []byte, platformID, channel string) (payload, error) {
	var raw manifestFile
	if err := json.Unmarshal(data, &raw); err != nil {
		return payload{}, setupError{msg: "The download manifest is not valid JSON."}
	}
	if strings.TrimSpace(raw.Version) == "" {
		return payload{}, setupError{msg: "The download manifest is missing a version."}
	}
	platforms := raw.Platforms
	if len(platforms) == 0 {
		platforms = raw.Artifacts
	}
	entry, ok := platforms[platformID]
	if !ok {
		return payload{}, setupError{msg: "The download manifest has no payload for " + platformID + "."}
	}
	sum := strings.ToLower(strings.TrimSpace(entry.SHA256))
	if entry.URL == "" {
		return payload{}, setupError{msg: "The " + platformID + " payload is missing a URL."}
	}
	if len(sum) != 64 {
		return payload{}, setupError{msg: "The " + platformID + " payload is missing a SHA-256 checksum."}
	}
	filename := entry.Filename
	if filename == "" {
		filename = path.Base(entry.URL)
	}
	filename, err := safePayloadFilename(filename)
	if err != nil {
		return payload{}, err
	}
	kind := strings.ToLower(strings.TrimSpace(entry.Kind))
	if kind == "" {
		kind = kindFromName(filename)
	}
	ch := raw.Channel
	if ch == "" {
		ch = channel
	}
	return payload{
		Version:    raw.Version,
		Channel:    ch,
		PlatformID: platformID,
		URL:        entry.URL,
		SHA256:     sum,
		Size:       entry.Size,
		Filename:   filename,
		Kind:       kind,
	}, nil
}

func kindFromName(filename string) string {
	lower := strings.ToLower(filename)
	switch {
	case strings.HasSuffix(lower, ".zip"):
		return "zip"
	case strings.HasSuffix(lower, ".dmg"):
		return "dmg"
	case strings.HasSuffix(lower, ".exe"):
		return "nsis"
	case strings.HasSuffix(lower, ".msi"):
		return "msi"
	default:
		return "file"
	}
}

func loopbackHost(host string) bool {
	h := strings.ToLower(host)
	return h == "127.0.0.1" || h == "localhost" || h == "::1"
}

func requireDownloadURL(raw, field string) (string, error) {
	parsed, err := url.Parse(raw)
	if err != nil || parsed.Host == "" || parsed.User != nil {
		return "", setupError{msg: "The " + field + " must use HTTPS."}
	}
	if parsed.Scheme == "https" {
		return raw, nil
	}
	if parsed.Scheme == "http" && loopbackHost(parsed.Hostname()) {
		return raw, nil
	}
	return "", setupError{msg: "The " + field + " must use HTTPS."}
}

func safePayloadFilename(filename string) (string, error) {
	raw := strings.TrimSpace(filename)
	name := filepath.Base(raw)
	if name == "" || name == "." || name == ".." || strings.Contains(raw, "/") || strings.Contains(raw, "\\") || strings.Contains(raw, "..") {
		return "", setupError{msg: "The download manifest filename is not a safe file name."}
	}
	return name, nil
}

func containedCachePath(cache, filename string) (string, error) {
	safe, err := safePayloadFilename(filename)
	if err != nil {
		return "", err
	}
	dest := filepath.Join(cache, safe)
	root, err := filepath.Abs(cache)
	if err != nil {
		return "", err
	}
	abs, err := filepath.Abs(dest)
	if err != nil {
		return "", err
	}
	rel, err := filepath.Rel(root, abs)
	if err != nil || strings.HasPrefix(rel, "..") {
		return "", setupError{msg: "The download path escaped the cache folder."}
	}
	return abs, nil
}

func resolveURL(manifestURL, payloadURL string) (string, error) {
	parsed, err := url.Parse(payloadURL)
	if err == nil && (parsed.Scheme == "http" || parsed.Scheme == "https") {
		return requireDownloadURL(payloadURL, "payload URL")
	}
	base, err := url.Parse(manifestURL)
	if err != nil {
		return "", setupError{msg: "The payload URL must use HTTPS."}
	}
	ref, err := url.Parse(payloadURL)
	if err != nil {
		return "", setupError{msg: "The payload URL must use HTTPS."}
	}
	return requireDownloadURL(base.ResolveReference(ref).String(), "payload URL")
}

func downloadPayload(pl payload, dest string, opts options, report progressFn) error {
	partial := dest + ".partial"
	_ = os.Remove(partial)
	attempts := opts.retries
	if attempts < 1 {
		attempts = 1
	}
	var last error
	for attempt := 1; attempt <= attempts; attempt++ {
		if report != nil {
			report(progress{Stage: "download", Message: "Downloading " + appName + " " + pl.Version, Version: pl.Version, BytesTotal: pl.Size})
		}
		_, err := httpGetBytes(pl.URL, opts.timeoutSec, &partial, pl.Version, report)
		if err != nil {
			last = err
			_ = os.Remove(partial)
			if se, ok := err.(setupError); ok && se.retryable && attempt < attempts {
				time.Sleep(backoff(attempt))
				continue
			}
			return err
		}
		info, err := os.Stat(partial)
		if err != nil {
			last = setupError{msg: "The download did not finish.", retryable: true}
			_ = os.Remove(partial)
			continue
		}
		if pl.Size > 0 && info.Size() != pl.Size {
			last = setupError{msg: "The downloaded file size does not match the manifest.", retryable: true}
			_ = os.Remove(partial)
			if attempt < attempts {
				time.Sleep(backoff(attempt))
				continue
			}
			return last
		}
		if report != nil {
			report(progress{Stage: "verify", Message: "Verifying SHA-256 for " + appName + " " + pl.Version, Version: pl.Version})
		}
		sum, err := sha256File(partial)
		if err != nil {
			_ = os.Remove(partial)
			return setupError{msg: "The downloaded file could not be verified."}
		}
		if sum != pl.SHA256 {
			_ = os.Remove(partial)
			last = setupError{msg: "The downloaded file failed SHA-256 verification and was deleted.", retryable: attempt < attempts}
			if attempt < attempts {
				time.Sleep(backoff(attempt))
				continue
			}
			return last
		}
		if err := os.Rename(partial, dest); err != nil {
			_ = os.Remove(partial)
			return setupError{msg: "The verified download could not be saved."}
		}
		return nil
	}
	if last == nil {
		return setupError{msg: "The payload could not be downloaded."}
	}
	return last
}

func httpGetBytes(rawURL string, timeoutSec float64, dest *string, version string, report progressFn) ([]byte, error) {
	timeout := time.Duration(timeoutSec * float64(time.Second))
	client := &http.Client{
		Timeout: 0,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if _, err := requireDownloadURL(req.URL.String(), "redirect URL"); err != nil {
				return err
			}
			if len(via) >= 10 {
				return setupError{msg: "The download redirected too many times."}
			}
			return nil
		},
		Transport: &http.Transport{
			Proxy: http.ProxyFromEnvironment,
			DialContext: (&net.Dialer{
				Timeout: timeout,
			}).DialContext,
			TLSHandshakeTimeout:   timeout,
			ResponseHeaderTimeout: timeout,
			IdleConnTimeout:       timeout,
		},
	}
	req, err := http.NewRequest(http.MethodGet, rawURL, nil)
	if err != nil {
		return nil, setupError{msg: "The download URL is invalid."}
	}
	req.Header.Set("User-Agent", userAgent)
	resp, err := client.Do(req)
	if err != nil {
		var netErr net.Error
		if (errors.As(err, &netErr) && netErr.Timeout()) || strings.Contains(strings.ToLower(err.Error()), "timeout") {
			return nil, setupError{msg: "The download timed out. Check your internet connection and try again.", retryable: true}
		}
		return nil, setupError{msg: "Can't reach the Star Party download server. Check your internet connection and try again.", retryable: true}
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 500 {
		return nil, setupError{msg: fmt.Sprintf("The download server returned HTTP %d.", resp.StatusCode), retryable: true}
	}
	if resp.StatusCode >= 400 {
		return nil, setupError{msg: fmt.Sprintf("The download server returned HTTP %d.", resp.StatusCode)}
	}
	total := resp.ContentLength
	var out *os.File
	if dest != nil {
		out, err = os.Create(*dest)
		if err != nil {
			return nil, setupError{msg: "Could not write the download to disk."}
		}
		defer out.Close()
	}
	buf := make([]byte, 64*1024)
	var chunks []byte
	var done int64
	started := time.Now()
	lastEmit := time.Time{}
	for {
		n, readErr := resp.Body.Read(buf)
		if n > 0 {
			if out != nil {
				if _, err := out.Write(buf[:n]); err != nil {
					return nil, setupError{msg: "Could not write the download to disk."}
				}
			} else {
				chunks = append(chunks, buf[:n]...)
			}
			done += int64(n)
			if report != nil && (time.Since(lastEmit) >= 100*time.Millisecond || (total > 0 && done >= total)) {
				elapsed := time.Since(started).Seconds()
				if elapsed <= 0 {
					elapsed = 1e-6
				}
				report(progress{
					Stage:      "download",
					Message:    strings.TrimSpace("Downloading " + appName + " " + version),
					Version:    version,
					BytesDone:  done,
					BytesTotal: total,
					MBps:       (float64(done) / elapsed) / (1024 * 1024),
				})
				lastEmit = time.Now()
			}
		}
		if readErr == io.EOF {
			break
		}
		if readErr != nil {
			return nil, setupError{msg: "The download was interrupted. Check your internet connection and try again.", retryable: true}
		}
	}
	return chunks, nil
}

func sha256File(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func installPayload(pl payload, archive string, opts options, report progressFn) (string, error) {
	installDir := opts.installDir
	if installDir == "" {
		installDir = defaultInstallDir(pl.PlatformID)
	}
	if report != nil {
		report(progress{Stage: "install", Message: "Installing " + appName + " " + pl.Version, Version: pl.Version})
	}
	switch pl.Kind {
	case "zip", "app-zip":
		if err := installZip(archive, installDir, pl.PlatformID); err != nil {
			return "", err
		}
	case "nsis", "exe":
		if runtime.GOOS != "windows" && opts.installDir == "" {
			return "", setupError{msg: "The Windows installer payload can only be run on Windows."}
		}
		args := []string{"/S"}
		if opts.installDir != "" {
			args = append(args, "/D="+opts.installDir)
		}
		cmd := exec.Command(archive, args...)
		if err := cmd.Run(); err != nil {
			return "", setupError{msg: "The Star Party installer did not finish successfully."}
		}
	case "dmg":
		if runtime.GOOS != "darwin" {
			return "", setupError{msg: "A macOS disk image can only be installed on a Mac."}
		}
		if err := installDMG(archive, installDir); err != nil {
			return "", err
		}
	default:
		return "", setupError{msg: "Unsupported payload kind: " + pl.Kind}
	}
	ensureAppIcon(installDir, pl.PlatformID)
	if opts.installDir == "" {
		createAppShortcuts(installDir, pl.PlatformID)
	}
	return installDir, nil
}

func iconSearchPaths(filename string) []string {
	exe, _ := os.Executable()
	exeDir := filepath.Dir(exe)
	wd, _ := os.Getwd()
	return []string{
		filepath.Join(exeDir, filename),
		filepath.Join(wd, "assets", "icons", filename),
		filepath.Join(wd, filename),
	}
}

func ensureAppIcon(installDir, platformID string) {
	var dest string
	var names []string
	if strings.HasPrefix(platformID, "macos") {
		dest = filepath.Join(installDir, "Star Party.app", "Contents", "Resources", "starparty.icns")
		names = []string{"starparty_app.icns", "starparty.icns"}
	} else {
		dest = filepath.Join(installDir, "starparty.ico")
		names = []string{"starparty_app.ico", "starparty.ico"}
	}
	if _, err := os.Stat(dest); err == nil {
		return
	}
	for _, name := range names {
		for _, candidate := range iconSearchPaths(name) {
			if _, err := os.Stat(candidate); err == nil {
				_ = os.MkdirAll(filepath.Dir(dest), 0o755)
				in, err := os.Open(candidate)
				if err != nil {
					return
				}
				out, err := os.Create(dest)
				if err != nil {
					in.Close()
					return
				}
				_, _ = io.Copy(out, in)
				in.Close()
				out.Close()
				return
			}
		}
	}
}

func createAppShortcuts(installDir, platformID string) {
	if runtime.GOOS != "windows" || !strings.HasPrefix(platformID, "windows") {
		return
	}
	target := findLaunchTarget(installDir, platformID)
	if target == "" {
		return
	}
	icon := filepath.Join(installDir, "starparty.ico")
	if _, err := os.Stat(icon); err != nil {
		icon = target
	}
	home, _ := os.UserHomeDir()
	desktop := filepath.Join(envOr("USERPROFILE", home), "Desktop", "Star Party.lnk")
	startDir := filepath.Join(envOr("APPDATA", home), "Microsoft", "Windows", "Start Menu", "Programs", "Star Party")
	_ = os.MkdirAll(startDir, 0o755)
	writeWindowsShortcut(desktop, target, icon)
	writeWindowsShortcut(filepath.Join(startDir, "Star Party.lnk"), target, icon)
}

func writeWindowsShortcut(link, target, icon string) {
	script := "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($args[0]); $s.TargetPath = $args[1]; $s.WorkingDirectory = $args[2]; $s.IconLocation = $args[3]; $s.Save()"
	cmd := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-Command", script, link, target, filepath.Dir(target), icon)
	_ = cmd.Run()
}

func defaultInstallDir(platformID string) string {
	home, _ := os.UserHomeDir()
	if strings.HasPrefix(platformID, "windows") {
		local := os.Getenv("LOCALAPPDATA")
		if local == "" {
			local = filepath.Join(home, "AppData", "Local")
		}
		return filepath.Join(local, "StarParty")
	}
	if strings.HasPrefix(platformID, "macos") {
		return filepath.Join(home, "Applications")
	}
	return filepath.Join(home, ".local", "share", "StarParty")
}

func installZip(archive, installDir, platformID string) error {
	staging, err := os.MkdirTemp("", "starparty-install-")
	if err != nil {
		return setupError{msg: "Could not create a staging folder for the install."}
	}
	defer os.RemoveAll(staging)
	extract := filepath.Join(staging, "extract")
	if err := unzipSafe(archive, extract); err != nil {
		return err
	}
	source := extract
	entries, _ := os.ReadDir(extract)
	if len(entries) == 1 && entries[0].IsDir() {
		if _, err := os.Stat(filepath.Join(extract, "StarParty.exe")); err != nil {
			if _, err2 := os.Stat(filepath.Join(extract, "Star Party.app")); err2 != nil {
				source = filepath.Join(extract, entries[0].Name())
			}
		}
	}
	backup := ""
	if _, err := os.Stat(installDir); err == nil {
		backup = filepath.Join(staging, "backup")
		if err := copyTree(installDir, backup); err != nil {
			return setupError{msg: "Could not back up the existing Star Party install."}
		}
	}
	restore := func() {
		if backup == "" {
			return
		}
		_ = os.RemoveAll(installDir)
		_ = copyTree(backup, installDir)
	}
	if strings.HasPrefix(platformID, "macos") {
		appSrc := filepath.Join(source, "Star Party.app")
		if _, err := os.Stat(appSrc); err == nil {
			if err := os.MkdirAll(installDir, 0o755); err != nil {
				return setupError{msg: "Could not create the Applications folder."}
			}
			dest := filepath.Join(installDir, "Star Party.app")
			_ = os.RemoveAll(dest)
			if err := copyTree(appSrc, dest); err != nil {
				restore()
				return setupError{msg: "Install failed and the previous Star Party files were restored."}
			}
			return nil
		}
	}
	newDir := filepath.Join(staging, "new")
	if err := copyTree(source, newDir); err != nil {
		return setupError{msg: "The payload could not be unpacked."}
	}
	_ = os.RemoveAll(installDir)
	if err := os.Rename(newDir, installDir); err != nil {
		if err := copyTree(newDir, installDir); err != nil {
			restore()
			return setupError{msg: "Install failed and the previous Star Party files were restored."}
		}
	}
	return nil
}

func unzipSafe(archive, dest string) error {
	r, err := zip.OpenReader(archive)
	if err != nil {
		return setupError{msg: "The payload archive could not be opened."}
	}
	defer r.Close()
	if err := os.MkdirAll(dest, 0o755); err != nil {
		return setupError{msg: "Could not create the unpack folder."}
	}
	for _, f := range r.File {
		name := strings.ReplaceAll(f.Name, "\\", "/")
		if strings.HasPrefix(name, "/") || strings.Contains(name, "..") {
			return setupError{msg: "The payload archive contains an unsafe path."}
		}
		target := filepath.Join(dest, filepath.FromSlash(name))
		if !strings.HasPrefix(target, filepath.Clean(dest)+string(os.PathSeparator)) && target != filepath.Clean(dest) {
			return setupError{msg: "The payload archive contains an unsafe path."}
		}
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(target, 0o755); err != nil {
				return setupError{msg: "The payload archive could not be unpacked."}
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return setupError{msg: "The payload archive could not be unpacked."}
		}
		in, err := f.Open()
		if err != nil {
			return setupError{msg: "The payload archive could not be unpacked."}
		}
		out, err := os.OpenFile(target, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, f.Mode())
		if err != nil {
			in.Close()
			return setupError{msg: "The payload archive could not be unpacked."}
		}
		_, copyErr := io.Copy(out, in)
		in.Close()
		out.Close()
		if copyErr != nil {
			return setupError{msg: "The payload archive could not be unpacked."}
		}
	}
	return nil
}

func copyTree(src, dest string) error {
	return filepath.Walk(src, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(src, path)
		if err != nil {
			return err
		}
		target := filepath.Join(dest, rel)
		if info.IsDir() {
			return os.MkdirAll(target, info.Mode())
		}
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return err
		}
		in, err := os.Open(path)
		if err != nil {
			return err
		}
		defer in.Close()
		out, err := os.OpenFile(target, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, info.Mode())
		if err != nil {
			return err
		}
		defer out.Close()
		_, err = io.Copy(out, in)
		return err
	})
}

func launchApp(installDir, platformID string, report progressFn) error {
	target := findLaunchTarget(installDir, platformID)
	if target == "" {
		return setupError{msg: "Star Party was installed, but the launcher was not found in " + installDir + "."}
	}
	if report != nil {
		report(progress{Stage: "launch", Message: "Launching " + appName})
	}
	var cmd *exec.Cmd
	if strings.HasPrefix(platformID, "macos") && strings.HasSuffix(target, ".app") {
		cmd = exec.Command("open", target)
	} else {
		cmd = exec.Command(target)
		cmd.Dir = installDir
	}
	if err := cmd.Start(); err != nil {
		return setupError{msg: "Star Party was installed, but it could not be launched."}
	}
	return nil
}

func findLaunchTarget(installDir, platformID string) string {
	var candidates []string
	switch {
	case strings.HasPrefix(platformID, "windows"):
		candidates = []string{
			filepath.Join(installDir, "StarParty.exe"),
			filepath.Join(installDir, "Star Party", "StarParty.exe"),
		}
	case strings.HasPrefix(platformID, "macos"):
		candidates = []string{
			filepath.Join(installDir, "Star Party.app"),
			filepath.Join(installDir, "StarParty.app"),
		}
	default:
		candidates = []string{
			filepath.Join(installDir, "StarParty"),
			filepath.Join(installDir, "StarParty.exe"),
			filepath.Join(installDir, "starparty"),
		}
	}
	for _, c := range candidates {
		if _, err := os.Stat(c); err == nil {
			return c
		}
	}
	return ""
}

func installDMG(dmg, installDir string) error {
	mount, err := os.MkdirTemp("", "starparty-dmg-")
	if err != nil {
		return setupError{msg: "Could not create a mount point for the disk image."}
	}
	defer os.RemoveAll(mount)
	attach := exec.Command("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount, dmg)
	if out, err := attach.CombinedOutput(); err != nil {
		return setupError{msg: "The macOS disk image could not be opened: " + strings.TrimSpace(string(out))}
	}
	defer exec.Command("hdiutil", "detach", mount, "-quiet").Run()
	app := filepath.Join(mount, "Star Party.app")
	if _, err := os.Stat(app); err != nil {
		return setupError{msg: "The disk image does not contain Star Party.app."}
	}
	if err := os.MkdirAll(installDir, 0o755); err != nil {
		return setupError{msg: "Could not create the Applications folder."}
	}
	dest := filepath.Join(installDir, "Star Party.app")
	_ = os.RemoveAll(dest)
	if err := copyTree(app, dest); err != nil {
		return setupError{msg: "Star Party.app could not be copied from the disk image."}
	}
	return nil
}

func backoff(attempt int) time.Duration {
	d := time.Duration(1<<uint(attempt-1)) * time.Second
	if d > 4*time.Second {
		return 4 * time.Second
	}
	return d
}
