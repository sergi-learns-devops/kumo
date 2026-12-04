# AGENTS.md — instrucciones para IA que trabaje en kumo

kumo es una CLI en Rust (clap, dialoguer, ureq; sin async y sin `unsafe`) que recomienda tipos de instancia cloud
(GCP, AWS, Azure). Binario de ~1,7 MB. Documentación de uso en `README.md`, diseño inicial en `ARCHITECTURE.md`.

## Léelo antes de tocar precios

**Antes de modificar `src/pricing.rs`, `src/providers/azure.rs` o el pie de resultados de `src/output.rs`, lee
[`docs/pricing-findings.md`](docs/pricing-findings.md).** Documenta fallos verificados (precios de Windows en Azure,
paginación, RAM y vCPU inventados, descarga de AWS que nunca funciona) y la propuesta de arreglo en dos fases.
No lo vuelvas a descubrir ni empeores nada de lo que allí se describe.

## Comandos

```bash
cargo build --release      # binario en target/release/kumo
cargo test                 # 48 tests; deben pasar antes de proponer cambios
```

Si `cargo` no está en el `PATH`, localiza el toolchain de rustup antes de rendirte.

## Estructura

`src/`: `main.rs` (flujo y flags), `cli.rs`, `interactive.rs`, `recommend.rs` (scoring), `models.rs`, `output.rs`,
`pricing.rs` (descarga y caché de precios en `~/.kumo/catalog.json`), `workloads.rs` y `db_catalog.rs` (catálogos
especializados), `providers/{gcp,aws,azure}.rs` (catálogos y regiones), `config.rs` (`~/.kumo/config.toml`),
`updater.rs` (`kumo --update`).

## Releases y Homebrew

1. Subir la versión en `Cargo.toml`, commit y push a `main`.
2. Etiquetar `vX.Y.Z` y subir la etiqueta: el workflow **Release** ejecuta los tests, compila 4 plataformas y publica.
3. El workflow **Update Homebrew tap** actualiza `Formula/kumo-cli.rb` en el repo `homebrew-kumo` (necesita el secreto
   `HOMEBREW_TAP_TOKEN`; sin él se salta sin fallar).
4. La fórmula se llama `kumo-cli` porque `homebrew-core` ya tiene un `kumo` distinto (el binario sigue siendo `kumo`).

Los runners de macOS pueden tardar mucho en arrancar: espera o usa *Re-run*; no vuelvas a crear la etiqueta.

## Acuerdos con el mantenedor

- **No hagas commit, push, tag ni release sin una petición explícita.** Añade al *staging* ficheros concretos, no `git add -A`.
- Confirma antes de acciones destructivas o que afecten a sistemas compartidos (repos, taps, ficheros fuera del repo).
- `origin` usa un alias SSH de la cuenta personal. `gh` puede estar autenticado contra otro host: comprueba
  `gh auth status` antes de usarlo con este repo.
- El mantenedor habla español: responde y redacta documentos de análisis o diseño en español. README, código y mensajes
  de commit van en inglés.
- **Sé honesto con lo verificado:** distingue siempre lo comprobado con datos reales de lo supuesto, y no documentes como
  "en vivo" o "probado" lo que no lo sea. Si descubres un fallo propio, dilo.
- Al validar la fórmula de Homebrew usa un tap local temporal y limpia después (`brew untrust`, `brew untap`):
  `brew audit` puede clonar `homebrew-core` (1,5 GB) y no debe quedar en el equipo del mantenedor.
