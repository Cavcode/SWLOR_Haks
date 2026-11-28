"""Compile the authored scout chassis duration-effect model with the pinned compiler."""
from pathlib import Path
import argparse
import shutil
import tempfile
import CleanModels

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    source = ROOT / 'model_sources/speeders/sw_mountbike.mdl'
    target = ROOT / 'sw_vfx/sw_mountbike.mdl'
    with tempfile.TemporaryDirectory(prefix='swlor-speeder-') as directory:
        staging = Path(directory)
        output = staging / 'compiled'
        output.mkdir()
        CleanModels.run(CleanModels.find_compiler(), staging, 'compile', [source], output, 'compile.log')
        model = output / source.name
        CleanModels.validate_binary(model)
        if args.check:
            if not target.is_file() or target.read_bytes() != model.read_bytes():
                raise RuntimeError('Scout chassis differs from its authored model; rebuild it.')
        else:
            shutil.copyfile(model, target)
    print('Scout chassis checked.' if args.check else 'Scout chassis compiled.')

if __name__ == '__main__':
    main()
