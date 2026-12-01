# SAM custom build for the zip Lambdas (no Docker needed).
# Installs ONLY locked, hash-verified runtime dependencies, as Linux/arm64 wheels, then copies our code.
.PHONY: build-AppFunction build-LoadgenFunction

define lambda_build
	uv export --frozen --no-default-groups --no-emit-project --format requirements-txt > $(ARTIFACTS_DIR)/../requirements.lock
	uv pip install --target $(ARTIFACTS_DIR) --python-platform aarch64-manylinux2014 --python-version 3.13 \
		--only-binary :all: --require-hashes --no-cache -r $(ARTIFACTS_DIR)/../requirements.lock
	cp -r src $(ARTIFACTS_DIR)/src
	rm -rf $(ARTIFACTS_DIR)/src/gateway
	find $(ARTIFACTS_DIR) -name "__pycache__" -type d -prune -exec rm -rf {} +
endef

build-AppFunction:
	$(call lambda_build)

build-LoadgenFunction:
	$(call lambda_build)
	cp -r loadgen $(ARTIFACTS_DIR)/loadgen
