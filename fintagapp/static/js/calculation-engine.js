class XBRLCalculationEngine {
    constructor(options = {}) {
        this.filingJobId = options.filingJobId;
        this.csrfToken = options.csrfToken;

        this.calculations = [];
        this.loadedTabs = new Set();

        this.fieldValues = {};
        this.calculatedFields = new Set();

        this.calculationMap = {};
        this.reverseMap = {};

        this.debounceTimers = {};
        this.debounceDelay = options.debounceDelay || 300;

        this.onCalculationComplete = options.onCalculationComplete || (() => {});
        this.onValidationError = options.onValidationError || (() => {});
        this.onFieldUpdate = options.onFieldUpdate || (() => {});
    }

    // ================================
    // 🔹 LOAD CALCULATIONS
    // ================================
    async loadTabCalculations(tabCode) {
        tabCode = String(tabCode).trim();

        if (this.loadedTabs.has(tabCode)) {
            console.log("⚠️ Already loaded:", tabCode);
            return;
        }

        console.log("📥 Fetching calculations for tab:", tabCode);

        try {
            const res = await fetch(`/api/calculations/${this.filingJobId}/${tabCode}/`);
            const data = await res.json();

            if (data.status !== 'success') {
                console.error("❌ API error:", data);
                return;
            }

            const newCalcs = data.calculations || [];
            console.log(`📊 Received ${newCalcs.length} calculations`);

            if (newCalcs.length === 0) {
                console.warn("⚠️ No calculations returned for tab:", tabCode);
            }

            // Normalize keys
            newCalcs.forEach(calc => {
                calc.target_field_key = calc.target_field_key?.trim();
                calc.source_fields = (calc.source_fields || []).map(s => ({
                    field_key: s.field_key?.trim(),
                    weight: parseFloat(s.weight ?? 1)
                }));
            });

            this.calculations.push(...newCalcs);

            this.buildCalculationMap();

            this.loadedTabs.add(tabCode);

            this.bindInputEvents();
            this.initializeFieldValues();
            this.markCalculatedFields();

            console.log("✅ Loaded tab:", tabCode);
            console.log("📊 Total calculations:", this.calculations.length);

        } catch (e) {
            console.error("❌ Load failed:", e);
        }
    }

    // ================================
    // 🔹 BUILD MAPS (FIXED)
    // ================================
    buildCalculationMap() {
        this.calculationMap = {};
        this.reverseMap = {};
        this.calculatedFields.clear();

        for (const calc of this.calculations) {
            const target = calc.target_field_key;

            this.calculationMap[target] = calc;
            this.calculatedFields.add(target);

            for (const src of calc.source_fields) {
                const key = src.field_key;

                if (!this.reverseMap[key]) {
                    this.reverseMap[key] = [];
                }

                this.reverseMap[key].push(target);
            }
        }

        console.log("🗺️ Maps built:", {
            calculations: Object.keys(this.calculationMap).length,
            reverseKeys: Object.keys(this.reverseMap).length
        });
    }

    // ================================
    // 🔹 INPUT EVENTS (SAFE BIND)
    // ================================
    bindInputEvents() {
        console.log("🔗 Binding inputs...");

        document.querySelectorAll('.filing-input').forEach(input => {
            if (input.dataset.bound === "true") return;

            const key = input.dataset.key?.trim();
            if (!key) return;

            if (this.calculatedFields.has(key)) return;

            input.addEventListener('input', (e) => {
                this.handleInputChange(e.target);
            });

            input.dataset.bound = "true";
        });
    }

    // ================================
    handleInputChange(input) {
        const key = input.dataset.key?.trim();
        const value = this.parseValue(input.value);

        console.log(`📝 Changed: ${key} = ${value}`);

        clearTimeout(this.debounceTimers[key]);

        this.debounceTimers[key] = setTimeout(() => {
            this.fieldValues[key] = value;
            this.triggerCalculations(key);
            this.onFieldUpdate(key, value);
        }, this.debounceDelay);
    }

    // ================================
    triggerCalculations(changedKey) {
        console.log("🔄 Trigger:", changedKey);

        const queue = [...(this.reverseMap[changedKey] || [])];
        console.log("➡️ Affected:", queue);

        const processed = new Set();

        while (queue.length) {
            const target = queue.shift();

            if (processed.has(target)) continue;

            const calc = this.calculationMap[target];
            if (!calc) continue;

            this.executeCalculation(calc);
            processed.add(target);

            const next = this.reverseMap[target] || [];
            queue.push(...next);
        }

        console.log("✅ Done:", processed.size);
    }

    // ================================
    executeCalculation(calc) {
        let result = 0;

        console.log("🧮", calc.target_field_key);

        for (const src of calc.source_fields) {
            const val = this.fieldValues[src.field_key] || 0;
            result += val * src.weight;
        }

        const oldVal = this.fieldValues[calc.target_field_key] || 0;

        if (Math.abs(oldVal - result) > 0.000001) {
            this.fieldValues[calc.target_field_key] = result;
            this.updateFieldDisplay(calc.target_field_key, result);

            console.log("🔥 CALCULATED:", calc.target_field_key, "=", result);

            this.onCalculationComplete({
                targetField: calc.target_field_key,
                result: result
            });
        }
    }

    // ================================
    initializeFieldValues() {
        console.log("🔄 Init values...");

        document.querySelectorAll('.filing-input').forEach(input => {
            const key = input.dataset.key?.trim();
            if (!key) return;

            if (!this.calculatedFields.has(key)) {
                this.fieldValues[key] = this.parseValue(input.value);
            }
        });

        this.runAllCalculations();
    }

    // ================================
    runAllCalculations() {
        console.log("🔄 Running all...");

        const sorted = [...this.calculations]
            .sort((a, b) => (a.calculation_order || 9999) - (b.calculation_order || 9999));

        sorted.forEach(calc => this.executeCalculation(calc));
    }

    // ================================
    updateFieldDisplay(key, value) {
        const input = document.querySelector(`[data-key="${key}"]`);
        if (!input) return;

        input.value = this.formatValue(value);
    }

    // ================================
    markCalculatedFields() {
        document.querySelectorAll('.filing-input').forEach(input => {
            const key = input.dataset.key?.trim();

            if (this.calculatedFields.has(key)) {
                input.readOnly = true;
                input.classList.add('calculated-field');
            }
        });
    }

    // ================================
    parseValue(val) {
        if (!val) return 0;
        return parseFloat(val.toString().replace(/,/g, '')) || 0;
    }

    formatValue(val) {
        return new Intl.NumberFormat('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        }).format(val || 0);
    }

    // ================================
    debugGraph() {
        console.log("📊 CalcMap:", this.calculationMap);
        console.log("📊 ReverseMap:", this.reverseMap);
    }
}