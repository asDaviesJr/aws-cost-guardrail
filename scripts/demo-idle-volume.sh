#!/usr/bin/env bash
# Creates one small unattached EBS volume, runs the guardrail once, then deletes the volume.
# Purpose: capture a real alert. Cost: a 1 GiB gp3 volume for a few minutes, well under one cent.
# Usage: AWS_PROFILE=personal ./scripts/demo-idle-volume.sh
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
FUNCTION="$(terraform -chdir=infra output -raw function_name)"

VOL=$(aws ec2 create-volume --region "$REGION" --availability-zone "${REGION}a" --size 1 \
  --volume-type gp3 --tag-specifications 'ResourceType=volume,Tags=[{Key=Name,Value=guardrail-demo}]' \
  --query VolumeId --output text)
echo "Created $VOL"
trap 'aws ec2 delete-volume --region "$REGION" --volume-id "$VOL" && echo "Deleted $VOL"' EXIT

aws ec2 wait volume-available --region "$REGION" --volume-ids "$VOL"
aws lambda invoke --region "$REGION" --function-name "$FUNCTION" --cli-binary-format raw-in-base64-out \
  --payload '{}' /dev/stdout
echo
echo "Check your email for the alert."
