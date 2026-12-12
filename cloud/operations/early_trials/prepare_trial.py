#!/usr/bin/env python3
"""Prepare free SSH/network records and check an exact EC2 request without launching."""
from __future__ import annotations

import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]
AWS = ROOT / 'session_1/aws'
EXPECTED_ACCOUNT = '001048139794'
EXPECTED_ARN = f'arn:aws:iam::{EXPECTED_ACCOUNT}:user/cloud-final'
TAGS = [{'Key': 'Project', 'Value': 'CloudFinal'},
        {'Key': 'Name', 'Value': 'cloud-final-model-proof'}]
NAME = 'cloud-final-session1'


def call(*args: str, dry_run: bool = False):
    result = subprocess.run([str(AWS), *args, '--output', 'json', '--no-cli-pager',
                             '--cli-error-format', 'legacy'],
                            text=True, capture_output=True, timeout=60)
    if result.returncode:
        match = re.search(r'\(([A-Za-z0-9_.-]+)\)', result.stderr)
        code = match.group(1) if match else 'CLIError'
        if dry_run and code == 'DryRunOperation':
            return {'DryRunOperation': True}
        raise RuntimeError(f'AWS {args[0]} {args[1]} failed: {code}')
    return json.loads(result.stdout) if result.stdout.strip() else {}


def project_tagged(resource: dict) -> bool:
    return any(t.get('Key') == 'Project' and t.get('Value') == 'CloudFinal'
               for t in resource.get('Tags', []))


def main() -> None:
    os.umask(0o077)
    identity = call('sts', 'get-caller-identity')
    if identity.get('Account') != EXPECTED_ACCOUNT or identity.get('Arn') != EXPECTED_ARN:
        raise RuntimeError('Unexpected AWS identity; preparation stopped.')
    initial = json.loads((ROOT / '.local/preflight/initial_discovery.json').read_text())
    network = json.loads((ROOT / '.local/preflight/network_discovery.json').read_text())
    if not all(item['ok'] for item in initial.values()):
        raise RuntimeError('Initial discovery contains a failed check.')
    hardware = initial['hardware']['data']
    if hardware['Type'] != 'm7i-flex.large' or hardware['FreeTierEligible'] is not True:
        raise RuntimeError('Expected Free Tier instance type was not verified.')
    image = initial['images']['data'][0]
    if not (image['FreeTierEligible'] is True and image['Public'] is True
            and image['Owner'] == '099720109477' and not image.get('ProductCodes')):
        raise RuntimeError('Expected free public Canonical image was not verified.')

    active = call('ec2', 'describe-instances', '--filters',
                  'Name=tag:Project,Values=CloudFinal',
                  'Name=instance-state-name,Values=pending,running,stopping,stopped')
    if any(r['Instances'] for r in active['Reservations']):
        raise RuntimeError('An existing CloudFinal instance needs review; no duplicate prepared.')

    vpc = initial['vpcs']['data'][0]['Id']
    offered = set(network['offerings']['data'])
    subnets = sorted((s for s in network['subnets']['data']
                      if s['Default'] and s['PublicIp'] and s['State'] == 'available'
                      and s['Az'] in offered and s['FreeIPs'] >= 16), key=lambda s: s['Az'])
    if not subnets:
        raise RuntimeError('No default public subnet offers the required instance type.')
    subnet = subnets[0]
    cidr = str(ipaddress.IPv4Address(network['operator_ipv4']['data'])) + '/32'

    ssh_dir = ROOT / '.local/ssh'
    ssh_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = ssh_dir / NAME
    keys = call('ec2', 'describe-key-pairs', '--filters', f'Name=key-name,Values={NAME}',
                '--include-public-key')['KeyPairs']
    if not key.exists():
        if keys:
            raise RuntimeError('A cloud key already exists without its local private key.')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', NAME,
                        '-f', str(key)], check=True)
    public_key = key.with_suffix('.pub').read_text().split()[:2]
    if keys:
        if len(keys) != 1 or not project_tagged(keys[0]):
            raise RuntimeError('Existing SSH key does not belong to this project.')
        if keys[0].get('PublicKey', '').split()[:2] != public_key:
            raise RuntimeError('Cloud SSH key does not match the local public key.')
    else:
        call('ec2', 'import-key-pair', '--key-name', NAME, '--public-key-material',
             'fileb://' + str(key.with_suffix('.pub')), '--tag-specifications',
             json.dumps([{'ResourceType': 'key-pair', 'Tags': TAGS}]))

    groups = call('ec2', 'describe-security-groups', '--filters',
                  f'Name=group-name,Values={NAME}', f'Name=vpc-id,Values={vpc}')['SecurityGroups']
    if groups:
        if len(groups) != 1 or not project_tagged(groups[0]):
            raise RuntimeError('Existing security group does not belong to this project.')
        group = groups[0]
        group_id = group['GroupId']
    else:
        group_id = call('ec2', 'create-security-group', '--group-name', NAME,
                        '--description', 'CloudFinal CPU trial: operator SSH only',
                        '--vpc-id', vpc, '--tag-specifications',
                        json.dumps([{'ResourceType': 'security-group', 'Tags': TAGS}]))['GroupId']
        group = {'IpPermissions': []}
    permissions = group['IpPermissions']
    desired = [{'IpProtocol': 'tcp', 'FromPort': 22, 'ToPort': 22,
                'IpRanges': [{'CidrIp': cidr, 'Description': 'CloudFinal operator'}]}]
    if permissions:
        if len(permissions) != 1:
            raise RuntimeError('Unexpected existing ingress rules; manual review required.')
        rule = permissions[0]
        if not (rule.get('IpProtocol') == 'tcp' and rule.get('FromPort') == 22
                and rule.get('ToPort') == 22 and not rule.get('Ipv6Ranges')
                and not rule.get('UserIdGroupPairs') and not rule.get('PrefixListIds')
                and [v['CidrIp'] for v in rule.get('IpRanges', [])] == [cidr]):
            raise RuntimeError('Existing SSH source differs; manual review required.')
    else:
        call('ec2', 'authorize-security-group-ingress', '--group-id', group_id,
             '--ip-permissions', json.dumps(desired))

    trial_dir = ROOT / '.local/trial'
    trial_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    token_file = trial_dir / 'client-token'
    if not token_file.exists():
        token_file.write_text('cloud-final-' + uuid.uuid4().hex)
    request = {
        'ImageId': image['Id'], 'InstanceType': 'm7i-flex.large',
        'MinCount': 1, 'MaxCount': 1, 'KeyName': NAME,
        'ClientToken': token_file.read_text().strip(),
        'Placement': {'Tenancy': 'default'},
        'NetworkInterfaces': [{'DeviceIndex': 0, 'SubnetId': subnet['Id'],
                               'Groups': [group_id], 'AssociatePublicIpAddress': True,
                               'DeleteOnTermination': True}],
        'BlockDeviceMappings': [{'DeviceName': image['RootDevice'], 'Ebs': {
            'VolumeSize': 60, 'VolumeType': 'gp3', 'Iops': 3000, 'Throughput': 125,
            'Encrypted': True, 'KmsKeyId': 'alias/aws/ebs', 'DeleteOnTermination': True}}],
        'TagSpecifications': [{'ResourceType': kind, 'Tags': TAGS}
                              for kind in ('instance', 'volume')],
        'MetadataOptions': {'HttpEndpoint': 'enabled', 'HttpTokens': 'required',
                            'HttpPutResponseHopLimit': 1},
        'InstanceInitiatedShutdownBehavior': 'stop',
        'UserData': base64.b64encode((ROOT / 'session_1/bootstrap_host.sh').read_bytes()).decode(),
    }
    request_file = trial_dir / 'run-instances.json'
    request_file.write_text(json.dumps(request, indent=2) + '\n')
    checked = call('ec2', 'run-instances', '--cli-input-json', 'file://' + str(request_file),
                   '--dry-run', dry_run=True)
    if checked.get('DryRunOperation') is not True:
        raise RuntimeError('Expected DryRunOperation response was not received.')
    summary = {'IdentityVerified': True, 'DryRunOperation': True, 'InstancesLaunched': 0,
               'Region': 'us-east-1', 'InstanceType': 'm7i-flex.large',
               'ImageId': image['Id'], 'SubnetId': subnet['Id'], 'VpcId': vpc,
               'SecurityGroupId': group_id, 'SshKeyName': NAME,
               'SshSourceRestricted': True, 'PublicIngressPorts': [22],
               'EncryptedGp3GiB': 60, 'Iops': 3000, 'ThroughputMiBps': 125,
               'AutomaticStopAfterBootHours': 2}
    (trial_dir / 'preparation.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.SubprocessError, OSError, KeyError) as exc:
        raise SystemExit(str(exc)) from None
