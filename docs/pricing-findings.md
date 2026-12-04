# Hallazgos sobre precios y especificaciones de kumo

> Documento para quien (persona o IA) continúe el trabajo en este repositorio.
> Es un **análisis**: no hay cambios de código asociados. Todo lo que aquí se afirma indica si está
> verificado o no (sección 6).
>
> - Fecha del análisis: 2026-12-04
> - Versión analizada: v0.5.2 (HEAD `e710f20`), 48 tests pasando
> - Autoría: análisis hecho por una IA a petición del mantenedor; las conclusiones se apoyan en datos
>   reproducibles (sección 7).

## 1. Resumen

kumo presenta sus precios como "en vivo", pero hoy es así solo para Azure, y con defectos graves.

| Proveedor | Origen real de los precios | Problema |
|-----------|----------------------------|----------|
| AWS | Lista interna de 34 instancias (`build_aws_from_known_pricing`) | La descarga "en vivo" falla siempre y degrada en silencio (F5) |
| GCP | Tarifas internas por vCPU/GB (`build_gcp_from_known_pricing`) | Aproximadas; la respuesta de la API se ignora (F6) |
| Azure | API pública Retail Prices | Precios de Windows (F1), lectura incompleta (F2), RAM inventado (F3), vCPU mal parseados (F4) |

El pie de cada resultado dice `Prices from live (cached 24h)` para los tres, lo cual es falso para AWS y GCP (F6).

Consecuencia práctica: **las recomendaciones de Azure pueden ser incorrectas** (precio ~2x, RAM a la mitad o instancias
inexistentes con un score alto). AWS y GCP son coherentes pero estáticos.

## 2. Cómo funciona el flujo de precios (para situarse)

Todo está en `src/pricing.rs` salvo lo indicado.

1. `main.rs` llama a `pricing::init_live_pricing(cloud)` antes de recomendar.
2. `load_cache()` lee `~/.kumo/catalog.json` si tiene menos de 24 h (`CACHE_TTL_HOURS`). Si no, `download_all()` llama a
   `fetch_gcp_prices`, `fetch_aws_prices` y `fetch_azure_prices`; cada una cae a su `build_*_from_known_pricing()` si falla.
3. `save_cache()` guarda el resultado y `store_catalog()` lo deja en `OnceLock`s (`get_live_catalog`).
4. `recommend.rs` usa el catálogo "en vivo" para el workload General (`get_default_catalog`); los workloads intentan
   filtrarlo por patrones de familia (`workloads.rs`) y caen a catálogos estáticos; las bases de datos usan
   `db_catalog.rs` (estático).
5. `convert_instances` valida rangos (vCPU ≤ 1024, RAM ≤ 32768 GB, coste ≤ 1000 $/h) y filtra identificadores.

El texto "live (cached 24h)" del pie sale de `CATALOG_META` (`models.rs`) y se imprime en `output.rs`.

## 3. Hallazgos

### F1. Azure guarda precios de Windows

- **Causa:** en `fetch_azure_prices` el filtro `if !product_name.contains("Linux") && !product_name.contains("Virtual Machines")`
  deja pasar cualquier producto que contenga "Virtual Machines", incluidos los `... Series Windows`. Después
  `sort_by(name)` + `dedup_by(name)` conserva el primero de cada SKU, en el orden que devuelva la API, sin mirar el precio.
- **Evidencia** (región `eastus`, 2026-12-04, precio estándar por hora):

| SKU | Linux | Windows | Guardado por kumo |
|-----|-------|---------|-------------------|
| `Standard_E4s_v5` | $0,252 | $0,436 | **$0,436** |
| `Standard_F4s_v2` | $0,169 | $0,354 | **$0,354** |
| `Standard_B4ms` | $0,166 | $0,182 | **$0,182** |

### F2. Azure: solo se lee la primera página de la API

- **Causa:** `fetch_azure_prices` hace una única petición por prefijo (`Standard_B/D/E/F`) y nunca sigue `NextPageLink`.
- **Evidencia:** la API devuelve 1000 elementos por página. Para `Standard_D` hay 3106 (4 páginas) y para `Standard_E` 2942 (3 páginas):
  kumo ve el 32 % y el 34 %. `Standard_B` (268) y `Standard_F` (834) caben en una página.
- **Efecto:** faltan SKUs al azar. `Standard_D4s_v5` y `Standard_D16s_v5` no están en la caché; `D2s_v5` y `D8s_v5` sí.

### F3. Azure: el RAM se inventa con un ratio por serie

- **Causa:** `extract_azure_ram` hace `vCPUs × ratio` según la letra de la serie: B y D = 4, E = 8, F = 2, resto = 4.
  Falla en variantes de memoria baja o distinta.
- **Evidencia:** kumo guarda `Standard_D4pls_v6` con 4 vCPU / 16 GB. Microsoft Learn (serie Dplsv6) indica **4 vCPU / 8 GiB**
  (2 GiB por vCPU). Fuente: <https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/general-purpose/dplsv6-series>.
  En una prueba de comparación multi-cloud (agosto) esa instancia apareció con un score del 100 % para 4 vCPU / 16 GB.
- La API de precios **no incluye RAM**, así que no hay forma de leerlo ahí.

### F4. Azure: los vCPU se parsean mal en SKUs con vCPU restringidos

- **Causa:** `extract_azure_vcpus` toma todos los dígitos de la parte de tamaño del nombre. En `Standard_E128-64ads_v7`
  (128 vCPU totales, 64 activos) concatena `12864`.
- **Evidencia (caché del 2026-11-02):** 148 de 827 entradas de Azure siguen el patrón `X<total>-<activos>`.
  68 las descartan los límites de `convert_instances`; **80 sobreviven** y pueden recomendarse. Ejemplos:
  `Standard_F2-1amds_v7` figura con 21 vCPU / 42 GB y `Standard_E4-2ads_v7` con 42 vCPU / 336 GB.
- Además `extract_azure_family` deja 447 de 827 entradas en la familia `Other`.

### F5. AWS: la descarga "en vivo" nunca funciona

- **Causa:** `fetch_aws_prices` descarga `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/us-east-1/index.json`.
  Ese fichero pesa **484.550.249 bytes (~462 MiB)**, y `fetch_json` lee como máximo `MAX_RESPONSE_SIZE` = 10 MiB
  (`.take(MAX_RESPONSE_SIZE)`). El JSON queda truncado, `serde_json` falla y se devuelve `build_aws_from_known_pricing()`.
- **Evidencia:** la sección `aws` de `~/.kumo/catalog.json` tiene 34 entradas, con **exactamente los mismos nombres** que la lista
  interna del fallback. No hay ninguna entrada en vivo.
- **Historia:** el límite de 10 MiB se añadió el 2026-11-02 como endurecimiento de seguridad (evitar OOM por respuestas enormes)
  y nadie comprobó entonces que la ruta en vivo siguiera funcionando. Antes de eso, kumo bajaba los 484 MB completos en cada
  refresco y los cargaba en memoria como `String` + `serde_json::Value`, algo inaceptable para una herramienta ligera.
- **Coste añadido:** en cada refresco se descargan 10 MiB de AWS solo para tirarlos.

### F6. Otros problemas relacionados (menores)

- **Pie engañoso:** `CATALOG_META.last_updated = "live (cached 24h)"` se imprime para los tres proveedores en
  `display`, `display_multicloud` y `display_multiregion`.
- **GCP nunca es en vivo:** `fetch_gcp_prices` llama a la Cloud Billing API sin credenciales, pero el bucle que debería
  procesar la respuesta no extrae nada (`let _ = desc;`) y siempre se devuelve `build_gcp_from_known_pricing()`.
  Las tarifas (`rates` en esa función) son aproximadas.
- **El precio no depende de `--region`:** la región solo se valida y se muestra. AWS usa `us-east-1`, Azure `eastus`,
  GCP `us-central1`. La comparación multi-región devuelve el mismo precio en todas.
- **Ancho de banda estimado:** `InstanceType.network_gbps` es `0.0` en todos los catálogos y `effective_network_gbps()`
  estima 0,5 Gbps por vCPU (límites 0,5 a 100). `--min-network` filtra sobre esa estimación.
- **Descuentos fijos:** `committed_rates` y `spot_rates` (`models.rs`) son medias aproximadas, no datos reales.
- **`--update-catalog`:** `handle_update_catalog` (`main.rs`) borra la caché y llama a `init_live_pricing(CloudProvider::Gcp)`;
  el argumento se ignora (`_cloud`) y descarga los tres.

## 4. Propuesta

### Fase 1 (pequeña, publicable como v0.5.3)

1. **Azure: especificaciones curadas + precios en vivo solo por SKU.**
   - Las especificaciones salen de `src/providers/azure.rs` (44 SKUs); no se infiere nada del nombre.
   - Se consulta la API con grupos de hasta 8 SKUs: `armSkuName eq 'A' or armSkuName eq 'B' ...`, `armRegionName eq 'eastus'`,
     `priceType eq 'Consumption'`, **siguiendo `NextPageLink`**.
   - Se descartan los elementos cuyo `productName` contenga `Windows`, cuyo `meterName` contenga `Spot` o `Low Priority`, o con
     `unitPrice <= 0`. Se toma el precio mínimo por SKU.
   - Si un SKU no aparece, se conserva el precio curado.
   - **Prototipo ya hecho (fuera del repo):** 6 peticiones, ~3 s, 44/44 SKUs con precio Linux en vivo, y **todos dentro de ±5 %** de los precios
     curados. Esto valida los precios estáticos y el enfoque.
2. **AWS: dejar de descargar el fichero de 484 MB.** Usar los precios internos de forma explícita y marcarlos como tales.
3. **Etiquetar el origen por proveedor** (por ejemplo `PriceSource::{Live, BuiltIn}` guardado en la caché) y que el pie lo diga:
   p. ej. `Prices: AWS built-in · Azure live (cached 24h) · GCP built-in rates`.
4. **Auditar `azure.rs` contra Microsoft Learn** (vCPU y RAM de cada SKU). Hoy solo se han contrastado sus **precios**, no sus
   especificaciones (ver sección 6). Esta fase depende de que esas especificaciones sean correctas.
5. Tests con fixtures JSON (elementos Windows/Linux/Spot/LowPriority mezclados y respuesta paginada simulada) y un test que
   garantice que ningún SKU de Azure se construye ya a partir de ratios inferidos.
6. Actualizar README (sección *Pricing* y fila 18 del roadmap), subir a v0.5.3 y etiquetar. El workflow `update-tap.yml`
   actualiza el tap de Homebrew solo si existe el secreto `HOMEBREW_TAP_TOKEN`.

**Criterios de aceptación de la fase 1**
- Ningún camino del código solicita el fichero de 484 MB de AWS.
- Con el fixture de la API, el parser devuelve solo precios Linux estándar, uno por SKU, y recorre todas las páginas.
- Ningún SKU de Azure tiene RAM o vCPU calculados a partir de su nombre.
- El pie de cada resultado indica el origen real de los precios de cada proveedor.

### Fase 2 (la solución de fondo, más trabajo)

Un workflow programado (por ejemplo semanal, más lanzamiento manual) que genere un `catalog.json` pequeño y lo publique;
kumo descargaría solo ese fichero.

- El procesado pesado (los 484 MB de AWS, la paginación de Azure, GCP) ocurre en CI, no en el equipo del usuario.
- Habilita **precios por región**, que hoy no existen.
- Esquema versionado, con `generated_at`, origen por proveedor, especificaciones y precios; descarga con límite (~2 MiB)
  y verificación de checksum SHA-256, igual que `--update`.
- El cliente deja de contener parsers de APIs de terceros y mantiene como fallback los datos embebidos.
- Riesgos: dependencia de la disponibilidad del repo y del cron (mostrar la antigüedad del catálogo en el pie);
  integridad del dato publicado (validar esquema y rangos en el cliente, como ya hace `convert_instances`).

**Decisiones que corresponden al mantenedor** (no asumir): cómo obtener AWS en CI (ficheros bulk por región o la API
`pricing:GetProducts` con credenciales), si usar una clave de la Cloud Billing API para GCP o mantener tarifas internas,
dónde publicar el catálogo (asset de release o rama de datos) y qué regiones cubrir.

## 5. Qué NO hacer

- **No subir `MAX_RESPONSE_SIZE` para "arreglar" AWS:** el límite es una protección deliberada y el fichero es de 484 MB.
- **No volver a inferir especificaciones desde el nombre del SKU** (F3 y F4).
- **No describir como "en vivo" en README o en el pie lo que no lo es.**
- **No hacer commit, push, tag ni release sin una petición explícita del mantenedor** (ver `AGENTS.md`).

## 6. Estado de verificación

**Verificado el 2026-12-04**

| Qué | Cómo |
|-----|------|
| F1 precios Linux/Windows | Consulta directa a la API Retail Prices (tabla de F1) |
| F2 paginación y porcentajes | Conteo de elementos y de `NextPageLink` por prefijo |
| F3 RAM de `D4pls_v6` | Página oficial de Microsoft Learn (serie Dplsv6) frente a la caché |
| F4 vCPU mal parseados | Análisis de las 827 entradas de la caché de Azure |
| F5 tamaño del fichero y fallback | `Content-Length` de la URL de AWS y comparación de nombres con el fallback |
| Prototipo de la fase 1 | Script externo contra la API: 6 peticiones, 44/44 SKUs, ±5 % |

**No verificado**

- Las **especificaciones** (vCPU/RAM) de `src/providers/azure.rs`: solo se contrastaron sus precios con la API, no sus datos técnicos.
- La exactitud de las tarifas internas de GCP y de los precios internos de AWS frente a los precios actuales.
- Que otras series de Azure fuera de las estudiadas tengan el mismo ratio erróneo; solo se comprobó `D4pls_v6` con una fuente oficial.

## 7. Cómo reproducirlo

```bash
# F1: precios Linux y Windows de un SKU en Azure
curl -sG 'https://prices.azure.com/api/retail/prices' \
  --data-urlencode "\$filter=serviceName eq 'Virtual Machines' and armRegionName eq 'eastus' and armSkuName eq 'Standard_E4s_v5' and priceType eq 'Consumption'" \
  | python3 -c "import sys,json; [print(i['unitPrice'], '|', i['productName'], '|', i['meterName']) for i in json.load(sys.stdin)['Items']]"

# F2: la primera página tiene 1000 elementos y hay más
curl -sG 'https://prices.azure.com/api/retail/prices' \
  --data-urlencode "\$filter=serviceName eq 'Virtual Machines' and armRegionName eq 'eastus' and priceType eq 'Consumption' and contains(armSkuName, 'Standard_D')" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(len(d['Items']), 'elementos; NextPageLink =', bool(d.get('NextPageLink')))"

# F5: tamaño real del fichero de AWS (comparar con MAX_RESPONSE_SIZE en src/pricing.rs)
curl -sSI -L https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/us-east-1/index.json | grep -i content-length

# F3/F4/F5: inspeccionar lo que kumo guardó (solo lectura)
python3 -c "
import json,os,re
c=json.load(open(os.path.expanduser('~/.kumo/catalog.json')))
print('AWS:',len(c['aws']),'entradas | Azure:',len(c['azure']),'entradas')
print('Azure con patrón X<total>-<activos>:',sum(bool(re.search(r'_[A-Za-z]+\d+-\d+',i['name'])) for i in c['azure']))
print([ (i['name'],i['vcpus'],i['ram_gb'],i['cost_hour_usd']) for i in c['azure'] if i['name']=='Standard_D4pls_v6'])"
```

## 8. Estado del repositorio al escribir este documento

- `e710f20` es lo último subido. Release v0.5.2 publicada y tap de Homebrew (`homebrew-kumo`) en 0.5.2.
- Sin commitear: `README.md` (instalación, desinstalación, precios y roadmap reescritos; la afirmación sobre AWS está
  corregida), `Makefile` (`make uninstall` cubre también `~/.local/bin`), este documento y `AGENTS.md`.
