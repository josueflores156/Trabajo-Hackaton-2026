# Similitud con el khipu modelo de Huánuco

Herramienta para comparar el khipu modelo de Huánuco (26 cuerdas) con un corpus de unos 600 khipus y listar los más parecidos. Da el mayor peso a la similitud de los **espaciados entre grupos de cuerdas**.

## Contenido del proyecto

| Archivo | Descripción |
|---|---|
| `comparar_khipu.py` | Script (v3) que calcula la similitud de cada khipu del corpus con el modelo y escribe un CSV. |
| `similitud_khipus.html` | Visor interactivo autocontenido con los 10 khipus más parecidos, el perfil de espaciados y el histograma de puntajes. |
| `modelo_huanuco.csv` | Cuerdas del modelo (se crea o actualiza con `--modelo-sqlite`). No incluido en esta entrega. |
| `resultados_comparacion.csv` | Salida del script: un puntaje por khipu. Se genera al ejecutar. |

## Cómo funciona la comparación

**Modelo (10 grupos comparados):**
- Registros estatales, cuerdas 1–6: construcción (1–2), inca y su hijo (3–4), territorios (5–6).
- Registros locales, cuerdas 7–21: extractores (4), tejedores (2), pastores (1), productores (4), cazadores (1) y artesanos (3).
- «Otros», cuerdas 22–24: se clasifican dentro de local.

**Puntaje:**
- El espaciado de cada grupo (columna `group_spacing_cm`) se compara en proporción al promedio de cada khipu, de modo que no depende de la escala.
- Los grupos se alinean con Needleman-Wunsch.
- Pesos: espaciados 60 %, número de cuerdas 20 %, color 10 %, patrón de igualdad de valores 5 %, subsidiarias 5 %.
- El puntaje final se multiplica por la raíz de la razón entre el número de grupos del khipu y el del modelo.
- El último grupo de cada khipu no tiene «siguiente», así que se trata como sin dato de espaciado.

**Cuerdas 25 (estatal) y 26 (local) del modelo, con valor 500 cada una:**
- Figuran en el modelo.
- Solo se comparan si el khipu del corpus **procede de la sierra del Perú**. En ese caso se contrastan con la penúltima y la última cuerda principal del khipu: valor relativo al promedio del khipu (70 %) y color (30 %).
- Si el khipu no es de la sierra, o no tiene procedencia registrada, se omiten y el puntaje es el de los 10 grupos.
- La sierra se detecta por términos en el texto de procedencia (lista `SIERRA_TERMINOS` en el script). Se pueden añadir términos con `--sierra-extra`.

## Requisitos

- Python 3.8 o superior.
- Solo biblioteca estándar para trabajar con SQLite y CSV.
- `pymysql` únicamente si el corpus está en MySQL: `pip install pymysql`.

## Datos de entrada necesarios

1. **Corpus de khipus**, en SQLite (uno o varios archivos) o MySQL, con una tabla `cord` que incluya al menos: `quipu_id`, `recorded_order`, `total_value`, `color_pattern`, `okr_level`, `okr_group_id` y `group_spacing_cm`.
2. **Modelo de Huánuco**, con identificador `QU1001` en la tabla `cord` de una base SQLite, o ya exportado como `modelo_huanuco.csv`.
3. **Procedencia de cada khipu**, de una de estas formas:
   - una columna `provenance` (o `procedencia`, `origin`, `provenience`) en la propia tabla `cord`;
   - un CSV o una base SQLite aparte, con `--procedencia`, `--proc-id` y `--proc-col`;
   - una columna 0/1 que ya indique sierra, con `--sierra-col`.

   Sin procedencia no se aplican las cuerdas 25 y 26 a ese khipu.

Los datos del corpus no se distribuyen con este repositorio.

## Reproducción paso a paso

1. Coloca en una misma carpeta `comparar_khipu.py`, tus bases SQLite y, si la procedencia está aparte, su CSV.

2. Genera el modelo y ejecuta la comparación (primera vez):
   ```bash
   python comparar_khipu.py \
       --db quipus.sqlite quipus__1_.sqlite quipus__2_.sqlite \
       --modelo modelo_huanuco.csv --modelo-sqlite quipus__3_.sqlite \
       --procedencia procedencia.csv --proc-id quipu_id --proc-col provenance
   ```
   Con un corpus en MySQL:
   ```bash
   python comparar_khipu.py --db mysql://usuario:clave@localhost:3306/quipus \
       --modelo modelo_huanuco.csv --procedencia procedencia.csv
   ```

3. Si el modelo ya está en `modelo_huanuco.csv`, omite `--modelo-sqlite`.

4. Revisa el resultado:
   - En pantalla verás el top 10 (se cambia con `--top`) y cuántos khipus recibieron las cuerdas 25 y 26.
   - `resultados_comparacion.csv` trae el puntaje, los espaciados, la procedencia, si se consideró sierra y la similitud de las cuerdas 25 y 26.

5. Detalle de un khipu concreto, con dibujo del modelo y del khipu:
   ```bash
   python comparar_khipu.py --db quipus.sqlite --modelo modelo_huanuco.csv --quipu QU0036
   ```

6. Ajustes frecuentes:
   - `--valor-extra 500` cambia el valor de las cuerdas 25 y 26.
   - `--sierra-extra Ancash Moquegua` añade términos que cuentan como sierra.
   - Los pesos y la segmentación están en la sección `CONFIGURACIÓN` del script.

### Sobre el visor HTML

`similitud_khipus.html` es una página estática con los resultados incrustados en el propio archivo; basta abrirla en un navegador. **El proyecto no incluye un generador del visor**: si cambias los datos de entrada o los pesos y vuelves a ejecutar el script, el HTML no se actualiza solo. Los datos incrustados corresponden a una ejecución previa del script (587 khipus comparados) y, en ese visor, las cuerdas 25 y 26 se muestran en el modelo en gris con valor 500 y no entran en los puntajes que muestra.

## Limitaciones

- La detección de sierra depende del texto de procedencia y de la lista de términos; los casos mixtos (por ejemplo Áncash, La Libertad, Arequipa) requieren una decisión explícita.
- Los valores de las cuerdas 25 y 26 se comparan en términos relativos al promedio de cada khipu, no en valor absoluto.
- Los pesos de la comparación son criterios del autor y no se han validado con una muestra de referencia.
- El script se probó con datos sintéticos; los resultados con el corpus real deben revisarse antes de usarse en un trabajo académico.

## Declaración de uso de IA

En este proyecto se usó **Claude**, un asistente de IA desarrollado por Anthropic, a través de la interfaz web claude.ai, en noviembre de 2026.

**Qué hizo la IA:**
- Escribió y modificó el código del script `comparar_khipu.py` y del visor `similitud_khipus.html`, incluida la condición de procedencia para las cuerdas 25 y 26.
- Redactó este README.
- Probó el script con datos sintéticos.

**Qué aportó el autor:**
- La definición del khipu modelo de Huánuco, la segmentación en grupos y los valores de las cuerdas 25 y 26.
- Los criterios de comparación, los pesos y la regla de aplicar las dos últimas cuerdas solo a khipus de la sierra.
- El corpus de khipus y su procedencia.
- La decisión de reducir la lista a los 10 khipus más parecidos.

**Responsabilidad:** el autor dirigió el trabajo mediante instrucciones y es responsable de revisar el código, los resultados y las conclusiones. Claude puede cometer errores y no verificó los resultados contra el corpus real. Las interpretaciones sobre los khipus y su significado son del autor, no de la IA.

## Autoría y licencia

Autor: _(completar)_
Licencia: _(completar)_
Fuente del corpus de khipus: _(completar)_
