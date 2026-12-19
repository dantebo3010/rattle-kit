# Rattle Contract for VS Code (scaffold)

Contract markdown highlighting plus live lint diagnostics from
`rattle-kit lsp`. Diagnostics are the same heuristics as
`rattle-kit lint` (missing sections, trivial ensures, vague words,
placeholders) with stable RK codes. Heuristic only; nothing here
proves a contract true.

## Install from source

No build step and no npm dependencies: the extension is plain
JavaScript with a minimal built-in LSP client.

```sh
pip install git+https://github.com/gsing120/rattle-kit  # not on PyPI yet; provides `rattle-kit lsp`
git clone https://github.com/gsing120/rattle-kit
cp -r rattle-kit/editors/vscode ~/.vscode/extensions/rattle-contract-0.1.0
```

Then reload VS Code (Developer: Reload Window). Open any
`*.contract.md` file, or a markdown file under a `contracts/`
directory, and diagnostics appear as you type.

## Settings

- `rattleKit.command`: path to the rattle-kit executable
  (default `rattle-kit` on PATH). The extension runs
  `<command> lsp` over stdio.
- `rattleKit.enableLsp`: set false for highlighting only.

Command palette: **Rattle: Restart Language Server**.

## Limits

Scaffold, not marketplace-published. Highlighting covers contract
section headings, placeholders, vague words, and inline code.
Diagnostics cover the lint rule set; hover, completion, and
go-to-definition are not implemented yet.
