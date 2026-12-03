{{- define "agents-openwebui-connector.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "agents-openwebui-connector.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{- define "agents-openwebui-connector.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{- define "agents-openwebui-connector.selectorLabels" -}}
app.kubernetes.io/name: {{ include "agents-openwebui-connector.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "agents-openwebui-connector.labels" -}}
helm.sh/chart: {{ include "agents-openwebui-connector.chart" . }}
{{ include "agents-openwebui-connector.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/* Call with (dict "context" . "component" "api"). */}}
{{- define "agents-openwebui-connector.componentLabels" -}}
{{ include "agents-openwebui-connector.selectorLabels" .context }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- define "agents-openwebui-connector.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "agents-openwebui-connector.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end }}

{{/* imagePullSecrets from values plus global, deduplicated by name. */}}
{{- define "agents-openwebui-connector.imagePullSecrets" -}}
{{- $g := ((.Values.global | default dict).imagePullSecrets) | default list }}
{{- $seen := dict }}
{{- $all := list }}
{{- range concat (.Values.imagePullSecrets | default list) $g }}
{{- if not (hasKey $seen .name) }}
{{- $_ := set $seen .name true }}
{{- $all = append $all . }}
{{- end }}
{{- end }}
{{- if $all }}
imagePullSecrets:
  {{- toYaml $all | nindent 2 }}
{{- end }}
{{- end }}

{{/* One secretKeyRef block. Call with (dict "ctx" . "existing" name "key" key "own" ownKey "set" bool "what" label).
     Uses the existing Secret when named, else the chart Secret key `own`; fails when neither is set. */}}
{{- define "agents-openwebui-connector.secretKeyRef" -}}
{{- if and .set .existing -}}
{{- fail (printf "agents-openwebui-connector: set only one of the %s value and its existing Secret" .what) -}}
{{- else if .existing -}}
name: {{ .existing | quote }}
key: {{ .key | default .own | quote }}
{{- else if .set -}}
name: {{ include "agents-openwebui-connector.fullname" .ctx | quote }}
key: {{ .own | quote }}
{{- else -}}
{{- fail (printf "agents-openwebui-connector: the %s is required (set the value or an existing Secret)" .what) -}}
{{- end -}}
{{- end }}

{{- define "agents-openwebui-connector.databaseRef" -}}
{{- $p := .Values.postgres -}}
{{- if and $p.url $p.existingSecret -}}
{{- fail "agents-openwebui-connector: set only one of postgres.url and postgres.existingSecret" -}}
{{- end -}}
{{- if not (or $p.url $p.existingSecret) -}}
{{- fail "agents-openwebui-connector: a Postgres connection is required: set postgres.url or postgres.existingSecret" -}}
{{- end -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" $p.existingSecret "key" $p.existingSecretKey "own" "database-uri" "set" (ne ($p.url | default "") "") "what" "database connection") -}}
{{- end }}

{{- define "agents-openwebui-connector.orchestratorRef" -}}
{{- $o := .Values.orchestrator -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" $o.existingSecret "key" $o.existingSecretKey "own" "orchestrator-token" "set" (ne ($o.token | default "") "") "what" "orchestrator token") -}}
{{- end }}

{{- define "agents-openwebui-connector.relayRef" -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" .Values.relayExistingSecret "key" .Values.relayExistingSecretKey "own" "relay-token" "set" (ne (.Values.relayToken | default "") "") "what" "relay token") -}}
{{- end }}

{{- define "agents-openwebui-connector.botRef" -}}
{{- $w := .Values.webui -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" $w.existingSecret "key" $w.botTokenKey "own" "bot-token" "set" (ne ($w.botToken | default "") "") "what" "bot token") -}}
{{- end }}

{{- define "agents-openwebui-connector.apiKeyRef" -}}
{{- $a := .Values.app -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" $a.existingSecret "key" $a.apiKeyKey "own" "app-api-key" "set" (ne ($a.apiKey | default "") "") "what" "app api key") -}}
{{- end }}

{{- define "agents-openwebui-connector.signingKeyRef" -}}
{{- $a := .Values.app -}}
{{- include "agents-openwebui-connector.secretKeyRef" (dict "ctx" . "existing" $a.existingSecret "key" $a.signingKeyKey "own" "signing-key" "set" (ne ($a.signingKey | default "") "") "what" "app signing key") -}}
{{- end }}

{{/* The admin token is optional: without it the App is registered by hand. */}}
{{- define "agents-openwebui-connector.adminEnabled" -}}
{{- if or (ne (.Values.webui.adminToken | default "") "") (and .Values.webui.existingSecret .Values.webui.adminTokenKey) -}}true{{- end -}}
{{- end }}

{{/* Settings ConfigMap data; no secret values. Fails on a bad env key. */}}
{{- define "agents-openwebui-connector.config" -}}
OWUI_ORCHESTRATOR_URL: {{ required "agents-openwebui-connector: orchestrator.url is required" .Values.orchestrator.url | quote }}
OWUI_WEBUI_URL: {{ required "agents-openwebui-connector: webui.url is required" .Values.webui.url | quote }}
OWUI_WEBUI_PUBLIC_URL: {{ required "agents-openwebui-connector: webui.publicUrl is required" .Values.webui.publicUrl | quote }}
OWUI_APP_URL: {{ required "agents-openwebui-connector: app.url is required" .Values.app.url | quote }}
OWUI_APP_SLUG: {{ .Values.app.slug | quote }}
OWUI_APP_NAME: {{ .Values.app.name | quote }}
OWUI_ARTIFACTS_BASE_URL: {{ required "agents-openwebui-connector: artifacts.baseUrl is required" .Values.artifacts.baseUrl | quote }}
OWUI_SHARED_HOSTS: {{ join "," .Values.artifacts.sharedHosts | quote }}
OWUI_HTTP_PORT: {{ .Values.ports.web | int | toString | quote }}
OWUI_SERVICE_PORT: {{ .Values.ports.service | int | toString | quote }}
OWUI_APP_PORT: {{ .Values.ports.app | int | toString | quote }}
OWUI_ARTIFACTS_PORT: {{ .Values.ports.artifacts | int | toString | quote }}
OWUI_ALLOWED_CIDRS: {{ join "," .Values.allowedCidrs | quote }}
{{- range $k, $v := .Values.env }}
{{- if not (hasPrefix "OWUI_" $k) }}
{{- fail (printf "agents-openwebui-connector: env key %q must start with OWUI_" $k) }}
{{- end }}
{{ $k }}: {{ $v | toString | quote }}
{{- end }}
{{- end }}

{{/* Container env: the settings ConfigMap and the secret values. */}}
{{- define "agents-openwebui-connector.env" -}}
envFrom:
  - configMapRef:
      name: {{ include "agents-openwebui-connector.fullname" . }}-settings
env:
  - name: OWUI_DATABASE_URL
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.databaseRef" . | nindent 8 }}
  - name: OWUI_ORCHESTRATOR_TOKEN
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.orchestratorRef" . | nindent 8 }}
  - name: OWUI_RELAY_TOKEN
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.relayRef" . | nindent 8 }}
  - name: OWUI_BOT_TOKEN
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.botRef" . | nindent 8 }}
  - name: OWUI_APP_API_KEY
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.apiKeyRef" . | nindent 8 }}
  - name: OWUI_SIGNING_KEY
    valueFrom:
      secretKeyRef:
        {{- include "agents-openwebui-connector.signingKeyRef" . | nindent 8 }}
  {{- if include "agents-openwebui-connector.adminEnabled" . }}
  - name: OWUI_ADMIN_TOKEN
    valueFrom:
      secretKeyRef:
        {{- if .Values.webui.existingSecret }}
        name: {{ .Values.webui.existingSecret | quote }}
        key: {{ .Values.webui.adminTokenKey | quote }}
        {{- else }}
        name: {{ include "agents-openwebui-connector.fullname" . | quote }}
        key: admin-token
        {{- end }}
  {{- end }}
{{- end }}
