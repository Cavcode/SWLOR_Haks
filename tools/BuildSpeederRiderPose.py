"""Compile the ride-only clip from SWLOR_Haks PR #450 onto today's body and robe rigs."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile

import CleanModels
import CompileModels
import RobeAnimationBanks as banks
from RobeAnimations import serialize_node
from RobePoseAudit import Model


ROOT = Path(__file__).resolve().parents[1]
CLIP = "sw_speeder"
DONOR = "pmh_ra999"
BODY_PREFIXES = {f"p{gender}{family}" for gender in "mf" for family in "hdeoz"}
# The legacy pose was fitted to a bike hung from the pelvis. Start the new
# ground-relative VFX at the seat height used by the scout attachment prototype.
SCOUT_SEAT_HEIGHT = 0.78


def model_source(model, pose, rotations):
    nodes = {name: {"parent": [DONOR if parent == 0 else model.nodes[parent][0]]}
             for name, parent, _, _, _ in model.nodes[1:]}
    for name, rotation in rotations.items():
        if name in nodes:
            row = [format(value, ".8g") for value in rotation]
            nodes[name]["orientationkey"] = [["0", *row], ["1", *row]]
    root = [format(value, ".8g") for value in (*pose["root"][:2], SCOUT_SEAT_HEIGHT)]
    for name in ("rootdummy", "rg_rootdummy"):
        if name in nodes:
            nodes[name]["positionkey"] = [["0", *root], ["1", *root]]
    dummy = serialize_node(DONOR, {"parent": ["NULL"]})
    geometry = dummy + "".join(serialize_node(name, {"parent": props["parent"]}) for name, props in nodes.items())
    animation = dummy + "".join(serialize_node(name, props) for name, props in nodes.items())
    return (f"newmodel {DONOR}\nsetsupermodel {DONOR} NULL\nclassification CHARACTER\n"
            f"setanimationscale 1\nbeginmodelgeom {DONOR}\n{geometry}endmodelgeom {DONOR}\n"
            f"newanim {CLIP} {DONOR}\nlength 1\ntranstime 0.2\nanimroot rootdummy\n"
            f"{animation}doneanim {CLIP} {DONOR}\ndonemodel {DONOR}\n").encode("ascii")


def append_clip(original, compiled, owner):
    donor = bytearray(compiled)
    source = Model(original, read_clips=False)
    part_ids = {node[0]: node[2] for node in source.nodes[1:]}
    for name, _, _, controllers, offset in Model(donor).clips[CLIP][1]:
        part = 0 if name == DONOR else part_ids[name]
        if controllers and part < 0:
            raise ValueError(f"{owner}/{name} has animation tracks but no native part ID")
        struct.pack_into("<i", donor, offset + 28, part)
    component, = banks.CompiledBridge(bytes(donor)).clips
    if banks.is_bank_name(owner):
        body = banks.CompiledBridge(original)
        clips = dict(zip(body.clip_names, body.clips))
        clips[CLIP] = component
        return body.pack(body.name, body.parent, [clips[name] for name in sorted(clips)])

    model_size, raw_size = struct.unpack_from("<2I", original, 4)
    if len(original) != 12 + model_size + raw_size:
        raise ValueError(f"Invalid model section sizes: {owner}")
    array, count = struct.unpack_from("<2I", original, 132)
    offsets = {}
    for index in range(count):
        pointer, = struct.unpack_from("<I", original, 12 + array + index * 4)
        name = original[20 + pointer:84 + pointer].split(b"\0", 1)[0].decode("ascii")
        offsets[name] = pointer
    offsets[CLIP] = model_size + 4 * (len(offsets) + 1)
    pointers = b"".join(struct.pack("<I", offsets[name]) for name in sorted(offsets))
    addition = pointers + component.relocated(offsets[CLIP], owner)
    result = bytearray(original[:12 + model_size] + addition + original[12 + model_size:])
    struct.pack_into("<I", result, 4, model_size + len(addition))
    struct.pack_into("<3I", result, 132, model_size, len(offsets), len(offsets))
    return bytes(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", help="Rebuild from the Git revision before this clip was added")
    args = parser.parse_args()
    source = ROOT / "model_sources/speeders/SpeederRiderPose.json"
    poses = json.loads(source.read_text(encoding="utf8"))
    manifest_path = ROOT / "tools/RobeRgbModels.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    aliases = defaultdict(dict)
    for wearer, nodes in manifest["garment_node_names"].items():
        if wearer[:3] not in BODY_PREFIXES:
            continue
        parent = CompileModels.supermodel((ROOT / f"sw_pt_root/{wearer}.mdl").read_bytes())
        for original, alias in nodes.items():
            aliases[parent][alias] = original

    paths = {Path(path).stem: path for path in manifest["files"] if Path(path).suffix == ".mdl"}
    targets = {f"{body}0": f"sw_pt_root/{body}0.mdl" for body in BODY_PREFIXES}
    targets.update({parent: paths[parent] for parent in aliases})
    outputs = {}
    inputs = manifest.setdefault("speeder_rider_inputs", {})
    with tempfile.TemporaryDirectory(prefix="swlor-rider-pose-") as directory:
        stage = Path(directory)
        compiler = CleanModels.find_compiler()
        for owner, relative in sorted(targets.items()):
            original = (ROOT / relative).read_bytes()
            if CLIP in Model(original).clips:
                if not args.baseline:
                    parser.error("Rider clip already installed. Supply --baseline to regenerate it.")
                if hashlib.sha256(original).hexdigest() != manifest["files"].get(relative):
                    raise ValueError(f"Current model has uncatalogued edits: {relative}")
                original = subprocess.check_output(["git", "show", f"{args.baseline}:{relative}"], cwd=ROOT)
                if CLIP in Model(original).clips:
                    raise ValueError(f"Baseline already contains {CLIP}: {relative}")
                if hashlib.sha256(original).hexdigest() != inputs.get(relative):
                    raise ValueError(f"Baseline does not match the recorded rider input: {relative}")
            inputs[relative] = hashlib.sha256(original).hexdigest()
            model = Model(original, read_clips=False)
            pose = poses["male" if owner[1] == "m" else "female"]
            rotations = dict(pose["bones"])
            rotations.update(poses["garment"]["rotations"])
            rotations.update({node: pose["bones"][bone] for node, bone in poses["garment"]["follow"].items()})
            rotations.update({alias: rotations[node] for alias, node in aliases[owner].items() if node in rotations})
            keyed = {name for name, _, part, _, _ in model.nodes if part >= 0}
            donor = stage / f"{DONOR}.mdl"
            donor.write_bytes(model_source(model, pose, {name: rotation for name, rotation in rotations.items() if name in keyed}))
            output = stage / "compiled"
            output.mkdir(exist_ok=True)
            CleanModels.run(compiler, stage, "compile", [donor], output, "compile.log")
            outputs[relative] = (owner, append_clip(original, (output / donor.name).read_bytes(), owner))
    for relative, (owner, binary) in outputs.items():
        (ROOT / relative).write_bytes(binary)
        digest = hashlib.sha256(binary).hexdigest()
        manifest["files"][relative] = digest
        if owner in manifest["animation_bank_sets"]:
            record = manifest["animation_bank_sets"][owner]
            record["source_sha256"] = hashlib.sha256(banks.join([
                (ROOT / paths[part]).read_bytes() for part in record["parts"]
            ])).hexdigest()
        manifest.get("model_builds", {}).pop(owner, None)
    if outputs:
        manifest["speeder_rider_clip"] = CLIP
        manifest["files"]["tools/ExtendRobeAnimations.py"] = hashlib.sha256(
            (ROOT / "tools/ExtendRobeAnimations.py").read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    print(f"Installed {CLIP} in {len(outputs)} body and robe models.")


if __name__ == "__main__":
    main()
