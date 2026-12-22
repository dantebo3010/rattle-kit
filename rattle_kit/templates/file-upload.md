# Contract: file upload handling

Use for any endpoint, form, or import path that accepts a file from a user
or another untrusted source and stores, processes, or later serves it.

## Requires (caller / environment)

- The caller states an allowlist of accepted file types, a maximum size
  per file, and a per-user storage quota before any upload is accepted.
- The caller provides a storage location outside the web root (or an
  object store) that is never executed, included, or served as code.
- The caller identifies the authenticated owner of the upload; anonymous
  uploads, if allowed at all, get stricter size and quota limits.

## Ensures (implementation)

- Filename sanitisation: the client-supplied filename is never used as a
  storage path. Strip directory components and path separators (`../`,
  absolute paths, backslashes, NUL bytes, leading dots), reject or
  neutralise reserved and dotfile names (`.env`, `.gitignore`, `CON`,
  `NUL`), and store under a server-generated name, keeping the original
  name only as display metadata.
- Size limits: the byte limit is enforced while streaming, not after the
  whole body is buffered, and an oversized or quota-exceeding upload is
  rejected and its partial data deleted.
- Content-type validation: the type is determined from the file contents
  (magic bytes / a real parser), never from the client-supplied
  `Content-Type` header or filename extension alone; a mismatch with the
  allowlist is rejected. Double extensions (`file.pdf.exe`,
  `file.php.jpg`) and extensionless executables do not slip through.
- Never execute: uploaded content is never executed, evaluated,
  deserialised with unsafe loaders, or extracted with archive paths that
  escape the destination (zip-slip); archives are unpacked entry by
  entry with the same filename, size, and type checks applied.
- Safe serving: downloads are served with a safe `Content-Type`,
  `Content-Disposition: attachment` where inline rendering is not
  required, and `X-Content-Type-Options: nosniff`, so an uploaded HTML or
  SVG file cannot run script in the application's origin.
- Failure modes: every rejection (bad name, too large, wrong type, quota)
  returns a clear error, leaves no partial or orphaned file behind, and
  does not leak server paths or other users' filenames.

## Test ideas

- Names: `../../etc/passwd`, `..\\windows\\win.ini`, `/abs/path.txt`,
  `.env`, `CON.txt`, `a/b/c.txt`, and a name with a NUL byte are rejected
  or stored under a safe generated name inside the upload directory.
- Types: an executable renamed to `.png`, a script with a forged
  `image/png` header, and `file.pdf.exe` are rejected by content checks.
- Limits: a file one byte over the limit and an upload that exceeds the
  user's quota are rejected with no partial file left on disk.
- Serving: an uploaded HTML file is downloaded as an attachment with
  `nosniff`, not rendered inline in the application origin.
- Archives: a zip containing `../evil.txt` or a symlink entry cannot
  write outside the extraction directory.

## Not covered

- Malware scanning, content moderation, and image/document transcoding.
- Authentication and authorisation of who may upload or download; see
  the auth-boundary template.
- Parsing the uploaded file's contents; see the untrusted-parser
  template.

## Assumptions

- Rattle is a research preview: adapt this template to your stack and
  verify each clause with your own tests before relying on it.
- The platform provides a content-sniffing or parsing library for the
  allowlisted types; if it does not, treat the upload as opaque data and
  never render it inline.
