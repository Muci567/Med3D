"""Convert an existing research prediction to the standard editing contract; no inference."""
import argparse
from pathlib import Path

from backend.research_handoff import adapt_recorded_tuned_liver


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = adapt_recorded_tuned_liver(args.image, args.run, args.output)
    print(f"Published research handoff {result['run_id']}; {result['target']['voxel_count']} candidate voxels; no new inference.")
