"""Offline regression: Node credential lookup must work with the worker's clean env."""
import argparse
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('image')
args = parser.parse_args()
script = """
import os from 'node:os';
import { S3Client } from '@aws-sdk/client-s3';
if (os.homedir() !== '/home/prompthive') throw new Error('Missing container OS user');
try {
  await new S3Client({region: 'us-west-1'}).config.credentials();
  throw new Error('Offline image unexpectedly contains credentials');
} catch (error) {
  if (error.name !== 'CredentialsProviderError') throw error;
}
console.log('Clean environment: OS home resolves, no embedded credentials, SDK fails safely offline');
"""
subprocess.run(['docker', 'run', '--rm', '--platform', 'linux/amd64', '--network', 'none',
                '--read-only', '--workdir', '/app/course_materials_pipeline', '--entrypoint', 'env',
                args.image, '-i', 'PATH=/usr/local/bin:/usr/bin:/bin', 'AWS_EC2_METADATA_DISABLED=true',
                'node', '--input-type=module', '-e', script], check=True)
