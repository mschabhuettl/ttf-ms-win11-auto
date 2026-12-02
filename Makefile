# Build and check the recipe package. Needs rpm-build, rpmlint, lpf, python3,
# python3-cryptography and genisoimage (and actionlint for "make lint").

NAME := ttf-ms-win11-auto
OUT := $(CURDIR)/build
RPMBUILD := rpmbuild --define "_sourcedir $(CURDIR)" --define "_topdir $(OUT)/rpmbuild" --define "_srcrpmdir $(OUT)"

.PHONY: srpm rpm lint test clean

srpm:
	$(RPMBUILD) -bs $(NAME).spec

rpm:
	$(RPMBUILD) -bb $(NAME).spec

lint: srpm rpm
	cp ttf-ms-win11.spec.in $(OUT)/ttf-ms-win11.spec
	rpmlint -r $(NAME).rpmlintrc $(NAME).spec $(OUT)/ttf-ms-win11.spec \
		$(OUT)/*.src.rpm $(OUT)/rpmbuild/RPMS/noarch/*.rpm
	bash -n extract-fonts.sh dnf-hook.sh tools/e2e-test.sh tools/test-udf-extent.sh tools/copr-project.sh
	if command -v actionlint >/dev/null; then actionlint; fi

GENERATED := fonts.sha256 $(NAME).spec ttf-ms-win11.spec.in

# The generated files must match data/image.json and data/rules.json.
test:
	python3 -B -m unittest discover -s tests
	tools/test-udf-extent.sh
	mkdir -p $(OUT)
	cat $(GENERATED) > $(OUT)/generated.before
	tools/recipe.py generate
	cat $(GENERATED) | cmp - $(OUT)/generated.before

clean:
	rm -rf $(OUT)
