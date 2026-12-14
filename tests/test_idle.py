import boto3
from moto import mock_aws

from guardrail.idle import scan_region

REGION = "us-east-1"


def _ami(ec2):
    return ec2.describe_images(Owners=["amazon"])["Images"][0]["ImageId"]


@mock_aws
def test_clean_account_has_no_findings():
    ec2 = boto3.client("ec2", region_name=REGION)
    assert scan_region(ec2, REGION) == []


@mock_aws
def test_finds_each_kind_of_idle_resource():
    ec2 = boto3.client("ec2", region_name=REGION)

    # Unattached volume.
    vol = ec2.create_volume(
        AvailabilityZone=f"{REGION}a",
        Size=8,
        VolumeType="gp3",
        TagSpecifications=[
            {"ResourceType": "volume", "Tags": [{"Key": "Name", "Value": "old-data"}]}
        ],
    )
    # Elastic IP with no association.
    eip = ec2.allocate_address(Domain="vpc")

    # One running instance (not idle) and one stopped instance (idle, holds its root volume).
    running = ec2.run_instances(ImageId=_ami(ec2), MinCount=1, MaxCount=1, InstanceType="t3.micro")
    stopped = ec2.run_instances(ImageId=_ami(ec2), MinCount=1, MaxCount=1, InstanceType="t3.micro")
    stopped_id = stopped["Instances"][0]["InstanceId"]
    ec2.stop_instances(InstanceIds=[stopped_id])

    # An Elastic IP attached to the running instance is in use, so it is not flagged.
    used = ec2.allocate_address(Domain="vpc")
    ec2.associate_address(
        AllocationId=used["AllocationId"], InstanceId=running["Instances"][0]["InstanceId"]
    )

    found = scan_region(ec2, REGION)
    by_kind = {}
    for r in found:
        by_kind.setdefault(r.kind, []).append(r)

    assert [r.resource_id for r in by_kind["ebs-volume"]] == [vol["VolumeId"]]
    assert '"old-data"' in by_kind["ebs-volume"][0].detail
    assert [r.resource_id for r in by_kind["elastic-ip"]] == [eip["AllocationId"]]
    assert [r.resource_id for r in by_kind["stopped-instance"]] == [stopped_id]
    assert "still holding 1 volume(s)" in by_kind["stopped-instance"][0].detail
