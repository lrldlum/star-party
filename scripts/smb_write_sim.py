#!/usr/bin/env python3
"""Writable SMB2 stand-in for the Send to ASIAIR wire test (test-only; never shipped).

Uses impacket's SimpleSMBServer (pip install impacket, in a throwaway venv) because Samba was not installable on
the build box. It speaks SMB 2.0.2 with guest access, which is what the ASIAIR offers.

    python scripts/smb_write_sim.py <port> <dir>
"""
import sys

from impacket import smbserver

port, root = int(sys.argv[1]), sys.argv[2]
s = smbserver.SimpleSMBServer(listenAddress="127.0.0.1", listenPort=port)
s.addShare("EMMC Images", root, "")
s.setSMB2Support(True)
s.setSMBChallenge("")
s.setLogFile("/dev/null")
s.start()
