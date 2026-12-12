#!/usr/bin/env python3
"""Read-only account checks; writes a nonsecret report, never launches resources.

Run: python3 session_1/preflight/account_preflight.py
Optional public-price fallback: --allow-public-price-fallback
AWS authentication is handled by session_1/aws. This helper never opens credential
or token files, requests credentials, or prints unfiltered CLI output/errors.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SESSION_DIR = Path(__file__).resolve().parent.parent
AWS = SESSION_DIR / "aws"
OUTPUT = SESSION_DIR.parent / ".local" / "preflight" / "account.json"
REGION = "us-east-1"
ACCOUNT = "001048139794"
USERNAME = "cloud-final"
INSTANCE_TYPE = "m7i-flex.large"
CANONICAL_OWNER = "099720109477"
MAX_IMAGE_AGE_DAYS = 90
PRICE_CSV = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/us-east-1/index.csv"
PUBLIC_QUOTES = {
    "instance": {"usd": "0.09576", "unit": "Hrs", "source_url": PRICE_CSV},
    "gp3": {
        "usd": "0.08", "unit": "GB-Mo",
        "source_url": "https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html",
    },
    "ipv4": {"usd": "0.005", "unit": "Hrs", "source_url": "https://aws.amazon.com/vpc/pricing/"},
}


class PreflightError(Exception):
    pass


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def aws_json(*arguments):
    env = dict(os.environ, AWS_PAGER="", AWS_CLI_AUTO_PROMPT="off",
               AWS_MAX_ATTEMPTS="2", AWS_RETRY_MODE="standard")
    command = [str(AWS), "--no-cli-pager", "--output", "json", "--region", REGION,
               "--cli-connect-timeout", "10", "--cli-read-timeout", "25", *arguments]
    try:
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=65)
    except subprocess.TimeoutExpired:
        raise PreflightError("CLI request timed out") from None
    except OSError:
        raise PreflightError("Project AWS wrapper could not be executed") from None
    if result.returncode:
        match = re.search(r"An error occurred \(([A-Za-z0-9_.-]+)\)", result.stderr)
        code = match.group(1) if match else "CLIError"
        raise PreflightError(f"{code}; verify project login and required read permissions")
    try:
        value = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        raise PreflightError("CLI returned an invalid JSON response") from None
    if not isinstance(value, dict):
        raise PreflightError("CLI returned an unexpected response shape")
    return value


def checked_identity(value):
    account = value.get("Account")
    arn = value.get("Arn")
    return {
        "account": account, "arn": arn,
        "matches_expected_identity": account == ACCOUNT and arn == f"arn:aws:iam::{ACCOUNT}:user/{USERNAME}",
    }


def parallel_requests(requests, errors):
    results = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {key: executor.submit(aws_json, *args) for key, args in requests.items()}
        for key, future in futures.items():
            try:
                results[key] = future.result()
            except PreflightError as exc:
                errors[key] = str(exc)
                results[key] = {}
    return results


def select_image(images, now):
    stable_name = re.compile(r"ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24\.04-amd64-server-\d{8}(?:\.\d+)?$")
    candidates = []
    for image in images:
        if not (image.get("OwnerId") == CANONICAL_OWNER and image.get("Public") is True
                and image.get("FreeTierEligible") is True and not image.get("ProductCodes", [])
                and image.get("State") == "available" and image.get("Architecture") == "x86_64"
                and image.get("RootDeviceType") == "ebs" and image.get("VirtualizationType") == "hvm"
                and stable_name.fullmatch(image.get("Name", ""))):
            continue
        try:
            created = timestamp(image["CreationDate"])
            age = (now - created).total_seconds() / 86400
            if age < 0 or age > MAX_IMAGE_AGE_DAYS:
                continue
            if image.get("DeprecationTime") and timestamp(image["DeprecationTime"]) <= now:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        candidates.append((created, image))
    if not candidates:
        return None
    created, image = max(candidates, key=lambda item: (item[0], item[1]["ImageId"]))
    root = next((item.get("Ebs", {}) for item in image.get("BlockDeviceMappings", [])
                 if item.get("DeviceName") == image.get("RootDeviceName")), {})
    return {
        "image_id": image["ImageId"], "name": image["Name"], "owner_id": image["OwnerId"],
        "creation_date": image["CreationDate"], "age_days": (now - created).days,
        "architecture": "x86_64", "root_device_type": "ebs",
        "root_device_name": image.get("RootDeviceName"), "root_snapshot_id": root.get("SnapshotId"),
        "public": True, "free_tier_eligible": True, "product_codes": [],
    }


def eligible_subnets(vpc_id, subnets, route_tables, gateways, offered_zones):
    attached = {gateway["InternetGatewayId"] for gateway in gateways
                if any(item.get("VpcId") == vpc_id and item.get("State") == "available"
                       for item in gateway.get("Attachments", []))}
    main = [table for table in route_tables
            if any(item.get("Main") is True for item in table.get("Associations", []))]
    eligible = []
    for subnet in subnets:
        if (subnet.get("VpcId") != vpc_id or subnet.get("State") != "available"
                or subnet.get("AvailabilityZone") not in offered_zones
                or subnet.get("AvailableIpAddressCount", 0) < 1):
            continue
        explicit = [table for table in route_tables if any(
            item.get("SubnetId") == subnet.get("SubnetId") for item in table.get("Associations", []))]
        tables = explicit or main
        public = next(((table, route) for table in tables for route in table.get("Routes", [])
                       if route.get("DestinationCidrBlock") == "0.0.0.0/0"
                       and route.get("State") == "active" and route.get("GatewayId") in attached), None)
        if public:
            table, route = public
            eligible.append({
                "subnet_id": subnet["SubnetId"], "availability_zone": subnet["AvailabilityZone"],
                "default_for_az": subnet.get("DefaultForAz", False),
                "available_ip_addresses": subnet["AvailableIpAddressCount"],
                "map_public_ip_on_launch": subnet.get("MapPublicIpOnLaunch", False),
                "route_table_id": table["RouteTableId"], "internet_gateway_id": route["GatewayId"],
                "requires_explicit_public_ipv4": not subnet.get("MapPublicIpOnLaunch", False),
            })
    return sorted(eligible, key=lambda item: (not item["default_for_az"], item["availability_zone"], item["subnet_id"]))


def parse_price(response, kind, now):
    candidates = []
    for encoded in response.get("PriceList", []):
        try:
            product = json.loads(encoded) if isinstance(encoded, str) else encoded
            details = product["product"]
            attributes = details["attributes"]
            if attributes.get("regionCode") != REGION:
                continue
            if kind == "instance":
                required = {"instanceType": INSTANCE_TYPE, "operatingSystem": "Linux",
                            "tenancy": "Shared", "preInstalledSw": "NA", "capacitystatus": "Used",
                            "operation": "RunInstances"}
                if any(attributes.get(key) != value for key, value in required.items()):
                    continue
                unit = "Hrs"
            else:
                required = {"volumeApiName": "gp3", "usagetype": "EBS:VolumeUsage.gp3",
                            "ebsAzConfiguration": "single-az"}
                if (details.get("productFamily") != "Storage"
                        or any(attributes.get(key) != value for key, value in required.items())):
                    continue
                unit = "GB-Mo"
            for term in product.get("terms", {}).get("OnDemand", {}).values():
                effective = timestamp(term["effectiveDate"])
                if effective > now:
                    continue
                for dimension in term.get("priceDimensions", {}).values():
                    if (dimension.get("unit") != unit or dimension.get("endRange") != "Inf"
                            or Decimal(dimension.get("beginRange", "-1")) != 0):
                        continue
                    rate = Decimal(dimension["pricePerUnit"]["USD"])
                    if not rate.is_finite() or rate <= 0:
                        continue
                    candidates.append((effective, {
                        "usd": str(rate), "unit": unit, "sku": details["sku"],
                        "effective_date": term["effectiveDate"], "description": dimension.get("description"),
                        "source": "aws_pricing_get_products", "retrieved_at": now.isoformat(),
                    }))
        except (ValueError, KeyError, TypeError, ArithmeticError):
            continue
    if not candidates:
        raise PreflightError(f"No unambiguous current USD {kind} On-Demand price found")
    latest_per_sku = {}
    for effective, candidate in sorted(candidates, key=lambda item: item[0]):
        latest_per_sku[candidate["sku"]] = candidate
    if len({Decimal(item["usd"]) for item in latest_per_sku.values()}) != 1:
        raise PreflightError(f"Conflicting {kind} prices require manual review")
    return sorted(latest_per_sku.values(), key=lambda item: (item["effective_date"], item["sku"]))[-1]


def public_quote(kind):
    return {**PUBLIC_QUOTES[kind], "source": "explicit_public_quote", "verified_on": "2026-11-27"}


def money(value):
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def cost_envelope(prices):
    compute = Decimal(prices["instance"]["usd"])
    gp3 = Decimal(prices["gp3"]["usd"])
    ipv4 = Decimal(prices["ipv4"]["usd"])
    storage = 60 * gp3 * Decimal(20) / 30
    base = 200 * compute + storage + 480 * ipv4
    envelope = (base + 10) * Decimal("1.25")
    pilot = {str(hours): money(hours * (compute + ipv4 + 60 * gp3 / 720)) for hours in (1, 2)}
    return {
        "assumptions": {"running_hours": 200, "storage_gib": 60, "retention_days": 20,
                        "planning_month_days": 30, "ipv4_hours": 480, "other_allowance_usd": "10",
                        "contingency_fraction": "0.25", "project_budget_usd": "60"},
        "compute_usd": money(200 * compute), "storage_usd": money(storage),
        "ipv4_usd": money(480 * ipv4), "base_usd": money(base),
        "allowance_and_contingency_total_usd": money(envelope),
        "reserve_within_budget_usd": money(Decimal(60) - envelope),
        "within_60_usd_budget": envelope <= 60,
        "pilot_usd_by_running_hours": pilot,
        "notes": ["Storage proration uses a 30-day planning month, not an exact invoice calculation.",
                  "Pilot totals cover only the stated time; retained storage continues billing.",
                  "200 running hours is a planning allowance, not an enforced spending cap.",
                  "Other account usage and available credits have not been queried."],
    }


def collect(allow_fallback):
    now = datetime.now(timezone.utc)
    report = {"schema_version": 1, "generated_at": now.isoformat(), "region": REGION,
              "status": "blocked", "cloud_mutations": False, "errors": {}, "checks": {},
              "account_plan": {"verified_by_cli": False,
                               "note": "Resource eligibility flags do not verify account Free plan status or credits; check Billing."}}
    try:
        identity = checked_identity(aws_json("sts", "get-caller-identity"))
        report["identity"] = identity
        if not identity["matches_expected_identity"]:
            report["errors"]["identity"] = "Expected only cloud-final in account 001048139794; no other AWS calls made"
            return report
    except PreflightError as exc:
        report["errors"]["identity"] = str(exc)
        return report
    requests = {
        "instance_type": ("ec2", "describe-instance-types", "--instance-types", INSTANCE_TYPE),
        "offerings": ("ec2", "describe-instance-type-offerings", "--location-type", "availability-zone",
                      "--filters", f"Name=instance-type,Values={INSTANCE_TYPE}"),
        "vpcs": ("ec2", "describe-vpcs", "--filters", "Name=is-default,Values=true"),
        "project_instances": ("ec2", "describe-instances", "--filters", "Name=tag:Project,Values=CloudFinal",
                              "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped"),
        "ebs_encryption": ("ec2", "get-ebs-encryption-by-default"),
        "ebs_key": ("ec2", "get-ebs-default-kms-key-id"),
        "images": ("ec2", "describe-images", "--owners", CANONICAL_OWNER, "--filters",
                   "Name=name,Values=ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*",
                   "Name=architecture,Values=x86_64", "Name=state,Values=available",
                   "Name=root-device-type,Values=ebs", "Name=virtualization-type,Values=hvm",
                   "Name=is-public,Values=true", "Name=free-tier-eligible,Values=true"),
        "instance_price": ("pricing", "get-products", "--service-code", "AmazonEC2", "--filters",
                           f"Type=TERM_MATCH,Field=instanceType,Value={INSTANCE_TYPE}",
                           "Type=TERM_MATCH,Field=regionCode,Value=us-east-1",
                           "Type=TERM_MATCH,Field=operatingSystem,Value=Linux",
                           "Type=TERM_MATCH,Field=tenancy,Value=Shared",
                           "Type=TERM_MATCH,Field=preInstalledSw,Value=NA",
                           "Type=TERM_MATCH,Field=capacitystatus,Value=Used",
                           "Type=TERM_MATCH,Field=operation,Value=RunInstances"),
        "gp3_price": ("pricing", "get-products", "--service-code", "AmazonEC2", "--filters",
                      "Type=TERM_MATCH,Field=regionCode,Value=us-east-1",
                      "Type=TERM_MATCH,Field=productFamily,Value=Storage",
                      "Type=TERM_MATCH,Field=volumeApiName,Value=gp3",
                      "Type=TERM_MATCH,Field=usagetype,Value=EBS:VolumeUsage.gp3",
                      "Type=TERM_MATCH,Field=ebsAzConfiguration,Value=single-az"),
    }
    result = parallel_requests(requests, report["errors"])
    specs = result["instance_type"].get("InstanceTypes", [])
    spec = next((item for item in specs if item.get("InstanceType") == INSTANCE_TYPE), {})
    zones = sorted({item["Location"] for item in result["offerings"].get("InstanceTypeOfferings", [])
                    if item.get("InstanceType") == INSTANCE_TYPE and item.get("Location")})
    report["instance_type"] = {
        "name": INSTANCE_TYPE, "free_tier_eligible": spec.get("FreeTierEligible"),
        "vcpus": spec.get("VCpuInfo", {}).get("DefaultVCpus"),
        "memory_mib": spec.get("MemoryInfo", {}).get("SizeInMiB"),
        "architectures": spec.get("ProcessorInfo", {}).get("SupportedArchitectures", []),
        "advertised_availability_zones": zones,
        "note": "Advertised offerings do not guarantee available launch capacity.",
    }
    report["image"] = select_image(result["images"].get("Images", []), now)
    instances = [item for reservation in result["project_instances"].get("Reservations", [])
                 for item in reservation.get("Instances", [])]
    report["existing_project_instances"] = [
        {"instance_id": item["InstanceId"], "state": item.get("State", {}).get("Name"),
         "instance_type": item.get("InstanceType"), "vpc_id": item.get("VpcId"),
         "subnet_id": item.get("SubnetId")} for item in instances]
    report["ebs_defaults"] = {
        "encryption_by_default": result["ebs_encryption"].get("EbsEncryptionByDefault"),
        "kms_key_id": result["ebs_key"].get("KmsKeyId"),
        "key_provenance_verified": False,
        "note": "Default key ID alone does not prove aws/ebs ownership; KMS provenance and encrypted launch authorization need review.",
    }
    vpcs = [item for item in result["vpcs"].get("Vpcs", [])
            if item.get("IsDefault") is True and item.get("State") == "available"]
    network = {"default_vpc_id": None, "eligible_public_subnets": [], "selected_subnet_id": None}
    if len(vpcs) == 1:
        vpc_id = vpcs[0]["VpcId"]
        details = parallel_requests({key: ("ec2", operation, "--filters", f"Name={filter_name},Values={vpc_id}")
                                     for key, operation, filter_name in [
                                         ("subnets", "describe-subnets", "vpc-id"),
                                         ("route_tables", "describe-route-tables", "vpc-id"),
                                         ("gateways", "describe-internet-gateways", "attachment.vpc-id")]}, report["errors"])
        subnets = eligible_subnets(vpc_id, details["subnets"].get("Subnets", []),
                                  details["route_tables"].get("RouteTables", []),
                                  details["gateways"].get("InternetGateways", []), zones)
        network.update(default_vpc_id=vpc_id, eligible_public_subnets=subnets,
                       selected_subnet_id=subnets[0]["subnet_id"] if subnets else None)
    report["network"] = network
    report["prices"] = {"ipv4": public_quote("ipv4")}
    for kind, response_key in [("instance", "instance_price"), ("gp3", "gp3_price")]:
        try:
            report["prices"][kind] = parse_price(result[response_key], kind, now)
        except PreflightError as exc:
            report["errors"].setdefault(response_key, str(exc))
            if allow_fallback:
                report["prices"][kind] = public_quote(kind)
    if all(kind in report["prices"] for kind in ("instance", "gp3")):
        report["cost_envelope"] = cost_envelope(report["prices"])
    report["checks"] = {
        "expected_identity": True,
        "instance_free_tier_flag": spec.get("FreeTierEligible") is True,
        "instance_x86_64_support": "x86_64" in spec.get("ProcessorInfo", {}).get("SupportedArchitectures", []),
        "instance_offered_in_region": bool(zones), "eligible_recent_stable_image": report["image"] is not None,
        "public_subnet_with_attached_igw": bool(network["eligible_public_subnets"]),
        "no_existing_project_instances": not instances and "project_instances" not in report["errors"],
        "ebs_default_key_reported": bool(report["ebs_defaults"]["kms_key_id"]),
        "prices_available": all(kind in report["prices"] for kind in ("instance", "gp3")),
        "planned_cost_below_60_usd": report.get("cost_envelope", {}).get("within_60_usd_budget", False),
    }
    if all(report["checks"].values()):
        report["status"] = "checks_passed_requires_review"
    report["review_required"] = [
        "Confirm current Free plan status and remaining credits in Billing.",
        "Confirm the chosen AMI, EBS KMS provenance, authorization, SSH source CIDR, and one-host deployment limit.",
        "This helper does not validate IAM permissions for mutations or authorize a launch.",
    ]
    return report


def save_report(report):
    OUTPUT.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=OUTPUT.parent,
                                         prefix=".account-", suffix=".json", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, OUTPUT)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def print_summary(report):
    print(f"Preflight: {report['status']}")
    print(f"Nonsecret report: {OUTPUT}")
    identity = report.get("identity", {})
    print(f"Identity verified: {identity.get('matches_expected_identity', False)}")
    if "instance_type" in report:
        instance = report["instance_type"]
        print(f"{INSTANCE_TYPE}: {instance['vcpus']} vCPU, {instance['memory_mib']} MiB; FreeTierEligible={instance['free_tier_eligible']}")
        print(f"Image: {(report.get('image') or {}).get('image_id', 'no eligible recent stable image')}")
        print(f"Public subnet: {report['network']['selected_subnet_id'] or 'none'}")
        print(f"Existing project instances: {len(report['existing_project_instances'])}")
    if "cost_envelope" in report:
        cost = report["cost_envelope"]
        print(f"200-hour/20-day cost envelope: ${cost['allowance_and_contingency_total_usd']}; budget reserve ${cost['reserve_within_budget_usd']}")
    for key, passed in report.get("checks", {}).items():
        if not passed:
            print(f"Needs attention: {key}")
    for key, error in sorted(report["errors"].items()):
        print(f"Read check {key}: {error}")
    print("Account Free plan/credits and mutation authorization still require review; no resources launched.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--allow-public-price-fallback", action="store_true",
                        help="Explicitly permit dated Nov 27, 2026 public price quotes when pricing API checks fail")
    args = parser.parse_args()
    report = collect(args.allow_public_price_fallback)
    try:
        save_report(report)
    except OSError:
        print("Could not atomically write the nonsecret preflight report", file=sys.stderr)
        return 2
    print_summary(report)
    return 0 if report["status"] == "checks_passed_requires_review" else 1


if __name__ == "__main__":
    sys.exit(main())
