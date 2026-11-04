"""Conservative mesh editing primitives; every caller must re-run quality checks."""
import numpy as np
import trimesh


def edit_mesh(mesh, *, face_indices=(), remove_faces=False, merge_tolerance=None,
              vertex_indices=(), translation_ras_mm=(0, 0, 0)):
    edited = mesh.copy()
    if any(type(i) is not int for i in list(vertex_indices) + list(face_indices)):
        raise ValueError("Selection indices must be integers")
    vertices = np.asarray(list(vertex_indices), dtype=int)
    delta = np.asarray(translation_ras_mm, dtype=float)
    if (vertices.ndim != 1 or (len(vertices) and (vertices.min() < 0 or vertices.max() >= len(mesh.vertices)))
            or delta.shape != (3,) or not np.isfinite(delta).all()):
        raise ValueError("Invalid vertex selection or RAS translation")
    edited.vertices[np.unique(vertices)] += delta
    indices = np.asarray(list(face_indices), dtype=int)
    if indices.ndim != 1 or (len(indices) and (indices.min() < 0 or indices.max() >= len(edited.faces))):
        raise ValueError("face_indices contains an invalid face index")
    if remove_faces and len(indices):
        keep = np.ones(len(edited.faces), dtype=bool)
        keep[indices] = False
        edited.update_faces(keep)
    if merge_tolerance is not None:
        if not np.isfinite(merge_tolerance) or merge_tolerance <= 0:
            raise ValueError("merge_tolerance must be finite and positive")
        edited.merge_vertices(digits_vertex=max(0, int(-np.log10(merge_tolerance))))
        edited.remove_unreferenced_vertices()
    # Cavity shells retain their signed volume, as in the shared reconstruction.
    trimesh.repair.fix_normals(edited, multibody=False)
    return edited
