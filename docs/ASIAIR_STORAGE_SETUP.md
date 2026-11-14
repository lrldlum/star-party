# ASIAIR storage

This is the disk and network setup, written so you can leave the ASIAIR saving lights somewhere the phone can read them. Sources are linked. Where ZWO's manual does not name a button, this page says so instead of guessing a menu.

## Built-in eMMC and a USB disk

The ASIAIR Plus User Manual V1.3 lists **32 GB or 256 GB of eMMC**, two USB 3.0 ports, and two USB 2.0 ports. The manual's data-cable section says to put the **primary camera and a USB flash drive on USB 3.0**, and the guide camera and mount on USB 2.0.

[ASIAIR Plus User Manual V1.3 (PDF)](https://i.zwoastro.com/wp-content/uploads/2026/03/65dcf5cda6be810ffda56fcaed20a573.pdf), sections 1.6, 2.1, and 3.2.8.

Section 3.2.8, Storage Settings, says the Plus **shows capacity for the built-in eMMC and for external USB storage**. Image Management can preview, export, and delete. The same manual's device diagram says the top bar includes a **Storage Space** icon, between the focuser and About.

Section 4.1, Image Export, says images on the eMMC can be **exported to a USB drive**, and that a **Type-C** connection can read the eMMC directly. ZWO's older transfer guide also walks through Storage Settings and Image Management, and it was written when the internal disk was still an SD card: [How to transfer images from ASIAIR (updated)](https://www.zwoastro.com/2020/03/31/asiair-guide-how-to-transfer-images-from-asiair-updated/).

ZWO staff, on the user forum, tell people to open the **Files settings page** before a session and confirm which volume is in use. The phrase they use for the internal disk is **"eMMC is in use"**. [Forum thread, new 256 GB Plus](https://bbs.zwoastro.com/d/18509-new-asiair-plus-256g-no-sd-slot).

A USB stick or SSD is the right place for a long run of 2600MC subs if your Plus is the 32 GB model. Use a USB 3 port, the one the manual assigns to the main camera and external storage.

## Format: exFAT is the practical choice

The ASIAIR Pro manual says a USB memory stick supports **FAT32, exFAT, and NTFS**. It also says a large disk (the manual's example is 128 GB to 512 GB) may need **its own power**, because the ASIAIR's USB power is not enough for reliable writes. [ASIAIR Pro manual, via ManualsLib](https://www.manualslib.com/manual/1925296/Zwo-Asiair-Pro.html).

On the official transfer guide, ZWO support replied to a customer that **NTFS and exFAT are both fine**, and that a 128 GB stick is fine. [Same transfer guide, comment from sara.liu, 28 September 2021](https://www.zwoastro.com/2020/03/31/asiair-guide-how-to-transfer-images-from-asiair-updated/).

The manual lists three formats and does not rank them. StackTogether suggests **exFAT** for a USB 3 flash drive or SSD because it is one of those three, it works on Windows and macOS, and it does not have FAT32's 4 GB file limit. Your 2600MC lights are about 50 MB, so the 4 GB limit is not the reason. The reason is a big disk that you will also use on a computer.

Format the disk on the computer, then confirm the ASIAIR sees it under Storage Settings. The Plus manual does not print a "choose save location" click-path beyond Storage Settings, Image Management, and the Files page note from ZWO staff. Use those, and check that the volume you want **is in use** before you press start.

Eject or switch away from the USB disk in the app, then use **Slide to Shutdown** under ASIAIR Settings, and wait the 5 to 10 seconds the manual asks for, before you pull the drive. [Manual V1.3, section 3.2.2](https://i.zwoastro.com/wp-content/uploads/2026/03/65dcf5cda6be810ffda56fcaed20a573.pdf).

## Home Wi-Fi, or the ASIAIR's own hotspot

**Hotspot.** The Plus manual, section 2.3, says: power on, wait about 15 seconds, join the hotspot named **`ASIAIR_xxxxxx`**, password **`12345678`**. It quotes a range of about 20 metres with nothing in the way. The printed quick guide says the same name and password. [Quick guide PDF](https://i.zwoastro.com/wp-content/uploads/2024/05/a3d452ba781a3f2f58cb4188dc660a5f.pdf).

On that hotspot, a computer reaches the share at **`\\10.0.0.1`** (Windows) or **`smb://10.0.0.1`** (Mac). That address is in ZWO's transfer guide, method three.

A phone joined only to this hotspot often has **no internet**. The Plus quick guide even warns that a Wi-Fi-only iPad cannot activate the unit until you switch networks. StackTogether expects that: the phone copies subs locally and uploads later.

**Home Wi-Fi.** Manual section 3.2.2 calls it **Wi-Fi Bridge mode**, under ASIAIR Settings → Network. After you follow the on-screen steps, the ASIAIR is on the house network and the manual says the phone **keeps internet access**. That is the mode you want for live upload.

The 2020 transfer guide calls the same idea **WiFi Station mode** and says to press the **exclamation point** to see the IP address, then type that address into the computer's file manager. The share you find is **read-only**. ZWO tells you to delete files from the ASIAIR app afterwards, not from the computer. [Transfer guide, methods two and three](https://www.zwoastro.com/2020/03/31/asiair-guide-how-to-transfer-images-from-asiair-updated/).

Wired Ethernet is the same idea with a cable. The transfer guide says to open **Wired Ethernet** and read the IP on the detail page.

If the hotspot name disappears, the manual's Wi-Fi recovery section says to hold **RESET** until the Wi-Fi light flashes. That resets the hotspot name, the password, and the bridge settings. Section 1.5 says the reset finishes in about 5 seconds.

## What the phone actually reads

ZWO's guide is clear that the network folder is **read-only**. Guest access with an empty password is what the ZWO user forum has described for years ([an early write-up](https://bbs.zwoastro.com/d/10439-file-transfer-from-air) called the volume "Images"; [a later one](https://bbs.zwoastro.com/d/14827-wifi-image-transfer-from-aa-to-a-mac) shows separate volumes for the microSD, a USB disk, and eMMC). A current observatory note maps **`\\<ip>\EMMC Images`** as guest. [Starfront's Windows transfer note](https://starfront.zendesk.com/hc/en-us/articles/52744596720916-Transfer-Files-from-Your-ASIAIR-Windows).

The on-disk session folders are not drawn in the Plus manual. They are the layout people and tools keep finding on that share:

- `Autorun/Light/<target>/` for a single-target autorun
- `Autorun/Dark`, `Autorun/Flat`, `Autorun/Bias` for calibration frames
- `Plan/Light/<target>/` for plan mode

ZWO staff have said Plan mode and Autorun **write FITS the same way** ([forum reply on a Plan-mode save problem](https://bbs.zwoastro.com/d/16296-file-saving-problem-in-plan-mode)). The manual's names for those modes are **Scheduled Imaging** and **Multiple Targets** (section 3.3). StackTogether watches the Light folders above, and it skips Dark, Flat, Bias, Preview, and anything already named like a master. It only reads.

The bridge and the phone copy a file only after its size has stopped changing, so a sub that is still being written is left alone.

## How much space a 2600MC night uses

From the [ASI2600 manual](https://i.zwoastro.com/zwo-website/manuals/ZWO_ASI2600_Manual_EN.pdf): **6248 × 4176**, **16-bit**. One light is 52,183,296 bytes, **about 50 MB**, before the JPEG preview. ZWO support has said that JPEG cannot be switched off ([transfer guide, reply to Simon, April 2021](https://www.zwoastro.com/2020/03/31/asiair-guide-how-to-transfer-images-from-asiair-updated/)).

| Night | Lights | FITS, roughly |
| --- | --- | --- |
| 4 hours at 300 s | 48 | 2.4 GB |
| 6 hours at 300 s | 72 | 3.6 GB |
| 4 hours at 60 s | 240 | 12 GB |
| 6 hours at 30 s | 720 | 36 GB |

A 32 GB eMMC is enough for a night of long subs and not enough for a night of short ones plus calibration frames you meant to keep. A 256 GB eMMC or a USB SSD is the comfortable disk. Leave headroom. A disk that fills mid-exposure is how Plan mode "saves" an empty folder, which is the failure ZWO attributed to a bad USB stick in the thread linked above.

## When it does not work

- **The share asks for a password.** Try guest, blank password. ZWO's own reply on the transfer guide said there isn't a separate account; some Windows 11 machines also refuse the older SMB signing. A forum workaround is `Set-SmbClientConfiguration -RequireSecuritySignature $false` in an admin PowerShell. That is a Windows setting, not a ZWO menu. [Forum thread](https://bbs.zwoastro.com/d/14103-windows-11-cannot-connect-to-asiair-plus-smb-share).
- **You are on the hotspot and the address is not 10.0.0.1.** The hotspot address in ZWO's guide is 10.0.0.1. On home Wi-Fi the address is whatever your router gave the ASIAIR. The transfer guide's exclamation-mark step is how you read it.
- **The phone app says it cannot open SMB.** Expo Go and the browser cannot. Use Import FITS, a development build, or `stacktogether-bridge watch-asiair`.
- **Files are on the USB stick in the ASIAIR but not when you plug the stick into the computer.** Confirm the volume that was in use, and shut down softly before unplugging. A half-written FITS will not plate-solve.
- **The disk is full in the app after you deleted files.** ZWO support has told people to format the stick in that case (transfer guide comments). Copy anything you still need first. StackTogether will not delete it for you.
