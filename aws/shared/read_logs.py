"""Read existing Firestore events as JSON Lines, oldest first / newest last.

On the configured host: pipe this script to docker exec -i prompthive-materials
python - questionGenerations --limit 100. This is read-only; it runs no models.
"""
import argparse
import json
import os


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('collection', choices=('questionGenerations', 'difficultyEstimates', 'hintGenerations'))
    parser.add_argument('--limit', type=int, default=100)
    args = parser.parse_args()
    # The single-host container fetches its existing secrets into process memory.
    # Local operators can instead use the logger's documented credential env vars.
    if os.path.isfile('/run/prompthive/config.json'):
        import launch
        os.environ.update(launch.configured_environment())
    from abscribe_backend.services.event_logger import read_recent_events
    for event in read_recent_events(args.collection, args.limit):
        print(json.dumps(event, default=str, ensure_ascii=False))


if __name__ == '__main__':
    main()
