package main

import "testing"

func TestSafePayloadFilenameRejectsTraversal(t *testing.T) {
	if _, err := safePayloadFilename("../../x.exe"); err == nil {
		t.Fatal("expected traversal filename to be rejected")
	}
	if _, err := safePayloadFilename("dir/StarPartySetup.exe"); err == nil {
		t.Fatal("expected nested filename to be rejected")
	}
	got, err := safePayloadFilename("StarPartySetup.exe")
	if err != nil || got != "StarPartySetup.exe" {
		t.Fatalf("safe name rejected: %v %q", err, got)
	}
}

func TestRequireDownloadURLRejectsPlainHTTP(t *testing.T) {
	if _, err := requireDownloadURL("http://evil.example/StarPartySetup.exe", "payload URL"); err == nil {
		t.Fatal("expected plain HTTP to be rejected")
	}
	if _, err := requireDownloadURL("https://app.polaroystarparty.com/StarPartySetup.exe", "payload URL"); err != nil {
		t.Fatal(err)
	}
	if _, err := requireDownloadURL("http://127.0.0.1:9/StarPartySetup.exe", "payload URL"); err != nil {
		t.Fatal(err)
	}
}

func TestRequireDownloadURLRejectsRedirectDowngrade(t *testing.T) {
	if _, err := requireDownloadURL("http://evil.example/payload.zip", "redirect URL"); err == nil {
		t.Fatal("expected HTTPS to HTTP redirect to be rejected")
	}
	if _, err := requireDownloadURL("https://app.polaroystarparty.com/payload.zip", "redirect URL"); err != nil {
		t.Fatal(err)
	}
	if _, err := requireDownloadURL("http://127.0.0.1:9/payload.zip", "redirect URL"); err != nil {
		t.Fatal(err)
	}
}

func TestContainedCachePathStaysInsideCache(t *testing.T) {
	dir := t.TempDir()
	got, err := containedCachePath(dir, "StarPartySetup.exe")
	if err != nil {
		t.Fatal(err)
	}
	if got == "" {
		t.Fatal("empty path")
	}
	if _, err := containedCachePath(dir, "../escape.exe"); err == nil {
		t.Fatal("expected escape to be rejected")
	}
}
