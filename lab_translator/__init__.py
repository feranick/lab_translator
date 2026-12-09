"""labt (lab_translator): the facility layer shared by the lab translators: ls6t (Raman, LabSpec), phnt (Phenom XL),
dsxt (DSX1000). See planning.md.

  web       the HTTP safeguards every labt web server uses (headers, bounded bodies, Host, key and POST checks)
  tls       the PC's names, the session's certificate and its fingerprint, the firewall rule
  codes     one-time codes: 8 characters, 5 minutes, one use, 5 tries, only the hash kept
  instrument  how a translator describes itself (Instrument, Limit)
  facility  modes, the policy, effective limits, refusals in the policy's words, the usage log (Facility)
  store     JSON written atomically, bounded tails

A translator pins one labt version; labt never imports a translator (it is given an `Instrument` description).
"""
__version__ = "2026.12.09.2"
PROTOCOL = 1            # the client <-> session wire (pair, the bearer token, /mcp): a change tells either to update
