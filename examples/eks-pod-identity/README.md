# Installing on EKS with Pod Identity

Crossplane gets AWS credentials from [EKS Pod Identity](https://docs.aws.amazon.com/eks/latest/userguide/pod-identities.html):
two roles, one for the providers and one for the composition function (lookups), no keys anywhere.

| ServiceAccount (crossplane-system) | Role | Permissions |
|---|---|---|
| `provider-aws` (every AWS provider, via `runtimeconfig.yaml`) | `xrd-registry-provider` | every `xrds/*/iam/provider-policy.json` |
| `function-pythonic` (the chart's function) | `xrd-registry-function` | lookups (`## Function permissions` in each IAM.md) + `cache/iam/function-policy.json` |

The cluster needs the `eks-pod-identity-agent` add-on.

## 1. IAM (once per account / cluster)

```bash
ACCOUNT=123456789012 CLUSTER=my-cluster REGION=us-west-2 OUT=/tmp/xrd-iam
hack/iam-bundle.py $OUT       # provider-N.json (packed under the 6144-char managed policy limit) + function.json
hack/iamcheck.py $OUT/*.json

cat > $OUT/trust.json <<JSON
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"pods.eks.amazonaws.com"},
 "Action":["sts:AssumeRole","sts:TagSession"],
 "Condition":{"StringEquals":{"aws:SourceAccount":"${ACCOUNT}"},
              "ArnEquals":{"aws:SourceArn":"arn:aws:eks:${REGION}:${ACCOUNT}:cluster/${CLUSTER}"}}}]}
JSON
for r in provider function; do
  aws iam create-role --role-name xrd-registry-$r --assume-role-policy-document file://$OUT/trust.json
done
for f in $OUT/provider-*.json $OUT/function.json; do
  n=xrd-registry-$(basename $f .json); r=provider; [[ $n == *function ]] && r=function
  aws iam create-policy --policy-name $n --policy-document file://$f
  aws iam attach-role-policy --role-name xrd-registry-$r --policy-arn arn:aws:iam::${ACCOUNT}:policy/$n
done
aws eks create-pod-identity-association --cluster-name $CLUSTER --region $REGION --namespace crossplane-system \
  --service-account provider-aws --role-arn arn:aws:iam::${ACCOUNT}:role/xrd-registry-provider
aws eks create-pod-identity-association --cluster-name $CLUSTER --region $REGION --namespace crossplane-system \
  --service-account function-pythonic --role-arn arn:aws:iam::${ACCOUNT}:role/xrd-registry-function
```

When an XRD's policy changes, rerun `hack/iam-bundle.py` and `aws iam create-policy-version --set-as-default`
for each policy (add a `provider-N` policy if the count grew).

## 2. Crossplane, providers, registry

```bash
CTX=my-cluster   # always name the context explicitly
helm --kube-context $CTX upgrade --install crossplane crossplane-stable/crossplane --version 2.5.0 \
  -n crossplane-system --create-namespace --wait
kubectl --context $CTX apply -f examples/eks-pod-identity/runtimeconfig.yaml
sed 's/runtimeConfigRef: { name: aws-emulator }/runtimeConfigRef: { name: provider-aws }/' hack/crossplane/providers.yaml \
  | kubectl --context $CTX apply -f -
kubectl --context $CTX wait providers.pkg.crossplane.io --all --for=condition=Healthy --timeout=10m
kubectl --context $CTX apply -f examples/eks-pod-identity/providerconfig.yaml
hack/chart-sync.sh   # copies python/ and xrds/ into the chart (what make install runs first)
helm --kube-context $CTX upgrade --install xrd-registry charts/xrd-registry -n crossplane-system --wait \
  -f examples/eks-pod-identity/values.yaml --set aws.accountId=$ACCOUNT
```

Check: provider pods have `AWS_CONTAINER_CREDENTIALS_FULL_URI` in their env
(`kubectl --context $CTX -n crossplane-system get pod -l pkg.crossplane.io/provider=provider-aws-s3 -o yaml | grep AWS_CONTAINER`).
Pods started before the association existed need a restart.
