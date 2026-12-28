"""Entrena `public/poseidon3d_000111_lower.ply`, el campo de referencia del visor.

    python scripts/campo_poseidon3d.py ARCADA.npz --salida public/poseidon3d_000111_lower.ply

`ARCADA.npz` es la 000111 de Poseidon3D (Kubík y Španěl, 2024, CC BY 4.0) tal como la deja
`scripts/fetch_poseidon3d.py` del repositorio `agentic-smart-health`: `pos` (N,3) en mm, `tri`
(M,3), `labels` (FDI por vértice, 0 = encía) y `zocalo` (qué caras son la base añadida).

Es la receta de los notebooks 03 y 04 de `dental-3dgs-lab`: 528 vistas sintéticas de 400 px (48
azimuts × 11 elevaciones, campo de 30°), una de cada ocho retenida, pérdida 0,8·L1 + 0,2·(1−SSIM),
densificación y poda, y armónicos esféricos de grado 2. Con un cambio: el fondo se
compone aparte. Sin eso el campo gasta gaussianas enormes, fuera de la arcada, en pintar el fondo.

Lo que se le hace a la malla antes de renderizarla, y que la licencia pide declarar:

- se quita el zócalo y se recorta la encía a `BANDA_ENCIA_MM` de los dientes;
- se centra y se gira: x = derecha-izquierda, y = hacia donde muerden los dientes, z = delante;
- se pinta en dos tonos según las etiquetas. **El color no se ha medido**: distingue diente y
  encía, y nada más.

Necesita GPU, `torch`, `gsplat` 1.5, `torchmetrics` y `vtk`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

LADO = 400
CAMPO_GRADOS = 30.0
AZIMUTS = [a / 2 for a in range(0, 720, 15)]
ELEVACIONES = list(range(50, -51, -10))
CADA_N = 8
ITERACIONES = 9000
GRADO_SH = 2
SEMILLA = 0
BANDA_ENCIA_MM = 6.0
DIENTE, ENCIA = (235, 222, 199), (201, 122, 114)
FONDO = (0.05, 0.05, 0.06)
C0 = 0.28209479177387814


def malla(ruta: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Posiciones en el marco del visor, caras y etiquetas, sin zócalo ni flecos."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    with np.load(ruta) as z:
        pos, tri, labels = z["pos"].astype(np.float64), z["tri"][~z["zocalo"]], z["labels"]
    lejos = cKDTree(pos[labels > 0]).query(pos)[0] > BANDA_ENCIA_MM
    tri = tri[~lejos[tri].any(1)]
    n = len(pos)
    lados = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]]])
    comp = connected_components(coo_matrix((np.ones(len(lados)), lados.T), (n, n)), False)[1]
    tri = tri[comp[tri[:, 0]] == np.argmax(np.bincount(comp[tri[:, 0]]))]
    usados, tri = np.unique(tri, return_inverse=True)
    pos, labels, tri = pos[usados], labels[usados], tri.reshape(-1, 3)

    codigos = [c for c in np.unique(labels) if c]
    centros = np.array([pos[labels == c].mean(0) for c in codigos])
    arriba = np.linalg.svd(centros - centros.mean(0))[2][2]
    if (pos[labels > 0].mean(0) - pos[labels == 0].mean(0)) @ arriba < 0:
        arriba = -arriba
    posicion = np.array(codigos) % 10
    delante = centros[posicion <= 2].mean(0) - centros[posicion >= 6].mean(0)
    delante -= (delante @ arriba) * arriba
    delante /= np.linalg.norm(delante)
    giro = np.stack([np.cross(arriba, delante), arriba, delante])
    pos = pos @ giro.T
    return (pos - (pos.min(0) + pos.max(0)) / 2).astype(np.float32), tri, labels


def vistas(pos: np.ndarray, tri: np.ndarray, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Las imágenes en [0, 1], las matrices cámara→mundo (OpenGL) y la focal en píxeles."""
    import vtk
    from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

    puntos = vtk.vtkPoints()
    puntos.SetData(numpy_to_vtk(pos, deep=1))
    caras = vtk.vtkCellArray()
    caras.SetData(numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(tri) + 1, 3, dtype=np.int64), deep=1),
                  numpy_to_vtkIdTypeArray(tri.astype(np.int64).ravel(), deep=1))
    color = numpy_to_vtk(np.where(labels[:, None] > 0, DIENTE, ENCIA).astype(np.uint8), deep=1)
    datos = vtk.vtkPolyData()
    datos.SetPoints(puntos)
    datos.SetPolys(caras)
    datos.GetPointData().SetScalars(color)
    mapeador = vtk.vtkPolyDataMapper()
    mapeador.SetInputData(datos)
    mapeador.SetColorModeToDirectScalars()
    actor = vtk.vtkActor()
    actor.SetMapper(mapeador)
    actor.GetProperty().SetSpecular(0.2)
    escena = vtk.vtkRenderer()
    escena.AddActor(actor)
    escena.SetBackground(*FONDO)
    ventana = vtk.vtkRenderWindow()
    ventana.SetOffScreenRendering(1)
    ventana.SetSize(LADO, LADO)
    ventana.AddRenderer(escena)
    camara = escena.GetActiveCamera()
    camara.SetViewAngle(CAMPO_GRADOS)
    escena.ResetCamera()
    base = camara.GetPosition(), camara.GetFocalPoint(), camara.GetViewUp()
    focal = (LADO / 2) / math.tan(math.radians(CAMPO_GRADOS) / 2)

    imagenes, poses, peor = [], [], 0.0
    for elevacion in ELEVACIONES:
        for azimut in AZIMUTS:
            camara.SetPosition(*base[0])
            camara.SetFocalPoint(*base[1])
            camara.SetViewUp(*base[2])
            camara.Azimuth(azimut)
            camara.Elevation(elevacion)
            camara.OrthogonalizeViewUp()
            escena.ResetCameraClippingRange()
            ventana.Render()
            captura = vtk.vtkWindowToImageFilter()
            captura.SetInput(ventana)
            captura.Update()
            crudo = vtk_to_numpy(captura.GetOutput().GetPointData().GetScalars())
            imagenes.append(crudo.reshape(LADO, LADO, -1)[::-1, :, :3].astype(np.float32) / 255)

            p, f, u = (np.array(v) for v in
                       (camara.GetPosition(), camara.GetFocalPoint(), camara.GetViewUp()))
            z = (p - f) / np.linalg.norm(p - f)
            x = np.cross(u, z) / np.linalg.norm(np.cross(u, z))
            c2w = np.eye(4)
            c2w[:3] = np.stack([x, np.cross(z, x), z, p], 1)
            poses.append(c2w)
            # Las poses se comprueban en cada vista contra lo que dibuja VTK.
            for w in pos[:: len(pos) // 4][:4]:
                a, b, c = np.linalg.inv(c2w)[:3] @ [*w, 1.0]
                dibujado = vtk.vtkCoordinate()
                dibujado.SetCoordinateSystemToWorld()
                dibujado.SetValue(*(float(v) for v in w))
                d = dibujado.GetComputedDoubleDisplayValue(escena)
                peor = max(peor, math.hypot(focal * a / -c + LADO / 2 - d[0],
                                            focal * b / -c + LADO / 2 - d[1]))
    if peor > 0.5:
        raise SystemExit(f"las poses no cuadran con las imágenes: {peor:.2f} px")
    print(f"{len(imagenes)} vistas · peor error de reproyección {peor:.1e} px")
    return np.stack(imagenes), np.stack(poses).astype(np.float32), focal


def entrena(pos: np.ndarray, imagenes: np.ndarray, poses: np.ndarray, focal: float,
            iteraciones: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Los parámetros del campo entrenado y sus cifras sobre las vistas retenidas."""
    import torch
    import torch.nn.functional as F
    from gsplat import rasterization
    from gsplat.strategy import DefaultStrategy
    from torchmetrics.functional import structural_similarity_index_measure as ssim

    torch.manual_seed(SEMILLA)
    np.random.seed(SEMILLA)
    gpu = torch.device("cuda")
    real = torch.from_numpy(imagenes)
    voltea = np.diag([1.0, -1.0, -1.0, 1.0]).astype(np.float32)
    camaras = torch.from_numpy(np.linalg.inv(poses @ voltea)).to(gpu)
    centro = LADO / 2
    k = torch.tensor([[focal, 0, centro], [0, focal, centro], [0, 0, 1]],
                     dtype=torch.float32, device=gpu)
    fondo = torch.tensor([FONDO], dtype=torch.float32, device=gpu)
    retenidas = np.arange(0, len(real), CADA_N)
    propias = np.setdiff1d(np.arange(len(real)), retenidas)

    semilla = torch.from_numpy(pos[::3]).to(gpu)
    tam = float(np.linalg.norm(pos.max(0) - pos.min(0)))
    n = len(semilla)
    p = {"means": semilla,
         "scales": torch.full((n, 3), math.log(tam * 0.005), device=gpu),
         "quats": torch.tensor([1.0, 0, 0, 0], device=gpu).repeat(n, 1),
         "opacities": torch.full((n,), math.log(0.1 / 0.9), device=gpu),
         "colors": torch.zeros((n, (GRADO_SH + 1) ** 2, 3), device=gpu)}
    p = {c: torch.nn.Parameter(v.clone()) for c, v in p.items()}
    pasos = {"means": 1.6e-4 * tam, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "colors": 2.5e-3}
    opts = {c: torch.optim.Adam([{"params": [v], "lr": pasos[c]}]) for c, v in p.items()}

    def pinta(i: list[int], q: dict[str, Any]) -> tuple[Any, Any]:
        img, alfa, info = rasterization(
            means=q["means"], quats=F.normalize(q["quats"], dim=-1), scales=torch.exp(q["scales"]),
            opacities=torch.sigmoid(q["opacities"]), colors=q["colors"], sh_degree=GRADO_SH,
            viewmats=camaras[i], Ks=k.expand(len(i), 3, 3), width=LADO, height=LADO)
        # A mano, porque la opción `backgrounds` de gsplat 1.5.3 falla en modo empaquetado.
        return img + (1 - alfa) * fondo, info

    @torch.no_grad()
    def psnr(q: dict[str, Any]) -> float:
        """PSNR por vista, y luego la media: así un lote no pesa más que otro."""
        return float(np.mean([-10 * math.log10(float(F.mse_loss(
            pinta([int(i)], q)[0][0].clamp(0, 1), real[i].to(gpu)))) for i in retenidas]))

    estrategia = DefaultStrategy(refine_stop_iter=int(iteraciones * 0.75))
    estado = estrategia.initialize_state(scene_scale=tam)
    t0 = time.time()
    for it in range(iteraciones):
        i = int(np.random.choice(propias))
        img, info = pinta([i], p)
        estrategia.step_pre_backward(p, opts, estado, it, info)
        diana = real[i].to(gpu)
        a, b = (v.permute(2, 0, 1)[None] for v in (img[0].clamp(0, 1), diana))
        perdida = 0.8 * F.l1_loss(img[0], diana) + 0.2 * (1 - ssim(a, b, data_range=1.0))
        for o in opts.values():
            o.zero_grad(set_to_none=True)
        perdida.backward()
        for o in opts.values():
            o.step()
        estrategia.step_post_backward(p, opts, estado, it, info, packed=True)
        if it % 1000 == 0 or it == iteraciones - 1:
            print(f"{it:5d} · {len(p['means']):,} gaussianas · {psnr(p):.2f} dB en retenidas"
                  f" · {time.time() - t0:.0f} s", flush=True)

    # Fuera las que no pintan: casi transparentes, o perdidas lejos de la arcada.
    limite = torch.from_numpy(np.abs(pos).max(0) + 2.0).to(gpu)
    quedan = (torch.sigmoid(p["opacities"]) > 1 / 255) & (p["means"].abs() < limite).all(1)
    podado = {c: v.detach()[quedan] for c, v in p.items()}
    cifras = {"gaussianas": int(quedan.sum()), "podadas": int((~quedan).sum()),
              "psnr_retenidas_sin_podar": round(psnr(p), 2), "psnr_retenidas": round(psnr(podado), 2),
              "vistas_entrenamiento": len(propias), "vistas_retenidas": len(retenidas),
              "iteraciones": iteraciones}
    return {c: v.cpu().numpy() for c, v in podado.items()}, cifras


def escribe(ruta: Path, p: dict[str, np.ndarray]) -> None:
    """El `.ply` estándar de 3DGS: escala en logaritmo, opacidad en logit y armónicos por canal."""
    n = len(p["means"])
    q = p["quats"] / np.linalg.norm(p["quats"], axis=1, keepdims=True)
    resto = p["colors"][:, 1:].transpose(0, 2, 1).reshape(n, -1)
    datos = np.concatenate([p["means"], np.zeros((n, 3)), p["colors"][:, 0], resto,
                            p["opacities"][:, None], p["scales"], q], 1).astype("<f4")
    campos = [*"xyz", "nx", "ny", "nz", *(f"f_dc_{i}" for i in range(3)),
              *(f"f_rest_{i}" for i in range(resto.shape[1])), "opacity",
              *(f"scale_{i}" for i in range(3)), *(f"rot_{i}" for i in range(4))]
    cabecera = ["ply", "format binary_little_endian 1.0",
                "comment Poseidon3D 000111 (Kubik y Spanel 2024), CC BY 4.0, obra derivada",
                "comment color no medido: dos tonos segun etiqueta de diente o encia",
                f"element vertex {n}", *(f"property float {c}" for c in campos), "end_header\n"]
    ruta.write_bytes("\n".join(cabecera).encode("ascii") + datos.tobytes())


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("npz", type=Path)
    a.add_argument("--salida", type=Path, required=True)
    a.add_argument("--iteraciones", type=int, default=ITERACIONES)
    o = a.parse_args()
    pos, tri, labels = malla(o.npz)
    print(f"{len(pos):,} vértices · {np.ptp(pos, 0).round(1)} mm · {len(np.unique(labels)) - 1} dientes")
    campo, cifras = entrena(pos, *vistas(pos, tri, labels), o.iteraciones)
    escribe(o.salida, campo)
    cifras["sha256"] = hashlib.sha256(o.salida.read_bytes()).hexdigest()
    cifras["caja_mm"] = [pos.min(0).round(1).tolist(), pos.max(0).round(1).tolist()]
    print(json.dumps(cifras, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
