# dental-3dgs-viewer

Visor web del campo de gaussianas entrenado con la receta de
[`dental-3dgs-lab`](https://github.com/lgarbayo/dental-3dgs-lab): abre en el
navegador el `.ply` de 3D Gaussian Splatting de un escaneo intraoral y permite
rotarlo, hacer zoom y desplazarlo.

**three.js + TypeScript**, con
[`@mkkellogg/gaussian-splats-3d`](https://github.com/mkkellogg/GaussianSplats3D)
como rasterizador de splats.

## Arrancar

```bash
npm install
npm run dev      # http://localhost:5173
```

Otros comandos: `npm run build` (a `dist/`), `npm run preview`, `npm run typecheck`.

## Qué se está viendo

Dos casos, en el desplegable de arriba a la derecha:

| caso | origen | gaussianas | PSNR retenidas |
|---|---|---|---|
| `P3D_000111_lower` | escaneo intraoral de **Poseidon3D** | 84 626 | 35,99 dB |
| `F1980_lower` | escaneo STL + fotos intraorales de **Bite2Text** | 130 485 | 31,50 dB |

Los dos `.ply` son obras derivadas de datasets con licencia propia; el detalle,
en [ATTRIBUTIONS.md](ATTRIBUTIONS.md).

### El caso de referencia

El caso `000111` (mandíbula) de Poseidon3D, entrenado con `gsplat` durante 9 000
iteraciones sobre 462 vistas sintéticas, y evaluado en 66 vistas retenidas
(**35,99 dB** de PSNR). Lo genera [`scripts/campo_poseidon3d.py`](scripts/campo_poseidon3d.py).
El color separa diente y encía según las etiquetas del conjunto: no está medido.

Es el **campo de gaussianas de verdad**, no una nube de puntos: el `.ply` está en
el formato estándar de 3DGS e incluye, por primitiva, posición, escala,
rotación (cuaternión), opacidad y color como **9 coeficientes de armónicos
esféricos por canal** (el DC más 8 de orden superior).

La receta es la del 3DGS de referencia: pérdida `0,8·L1 + 0,2·(1−SSIM)`,
densificación y poda (`DefaultStrategy`) y armónicos esféricos de grado 2 — por eso
el brillo cambia al girar el modelo.

## Estructura

```
index.html
vite.config.ts             cabeceras COOP/COEP + separación de chunks
LICENSE                    MIT, para el CÓDIGO
ATTRIBUTIONS.md            licencia y atribución de cada .ply
public/*.ply               campos entrenados, formato 3DGS estándar (ignorados por defecto)
scripts/campo_poseidon3d.py  entrena el campo de referencia (necesita GPU)
src/
  main.ts                  arranque
  SplatViewer.ts           ciclo de vida del visor
  InfoPanel.ts             ficha del caso sobre el lienzo
  config.ts                datos de cada caso y encuadre de cámara
  style.css
  types/gaussian-splats-3d.d.ts   la librería no publica tipos
```

## Licencias

El **código** es MIT ([LICENSE](LICENSE)). Los **campos de gaussianas no lo son**:
cada `.ply` es una obra derivada de un dataset dental y hereda su licencia.

- `public/poseidon3d_000111_lower.ply` — [Poseidon3D](https://zenodo.org/records/15608906)
  (Kubík y Španěl, 2024), **CC BY 4.0**: atribución obligatoria en cualquier derivado,
  incluido el `.ply` que se sirve aquí.
- `public/bite2text_f1980_lower.ply` — **Bite2Text** (UNIMORE / Univ. de Ferrara),
  **CC BY-NC-SA 4.0**: atribución, **sin uso comercial y compartir-igual**, así que ese
  fichero se redistribuye bajo esa misma licencia, no bajo la MIT del repositorio.

`public/*.ply` está en `.gitignore` a propósito: publicar un campo es una decisión
de licencia, no de código, y hace falta `git add -f` para forzarla. El caso de
CBCT (cohorte **ToothFairy**, CC BY-NC-SA 4.0 y con registro obligatorio) **no se
publica aquí** por ese motivo. Todo el detalle en [ATTRIBUTIONS.md](ATTRIBUTIONS.md).
