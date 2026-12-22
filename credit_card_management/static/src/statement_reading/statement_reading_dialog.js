import { Component, onMounted, onWillUnmount, proxy, t, usePlugin, useProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ActionPlugin } from "@web/webclient/actions/action_plugin";

const POLL_INTERVAL = 2000;
// Still queued after this many seconds: the scheduled action may be off.
const STALLED_AFTER = 90;

/**
 * Shown while the scheduled action reads the statement PDF with the AI.
 * It only polls the reading status; the next screen (statement or the
 * missing dates) is decided on the server.
 */
export class StatementReadingDialog extends Component {
    static template = "credit_card_management.StatementReadingDialog";
    static components = { Dialog };

    props = useProps({
        statementId: t.number(),
        origin: t.string(),
        wizardId: t.or([t.number(), t.boolean()]).optional(),
        handled: t.object(),
        close: t.function(),
    });

    setup() {
        this.orm = useService("orm");
        this.action = usePlugin(ActionPlugin);
        this.state = proxy({ status: "queued", seconds: 0 });
        this.started = Date.now();
        this.stopped = false;
        this.clock = setInterval(() => {
            this.state.seconds = Math.floor((Date.now() - this.started) / 1000);
        }, 1000);
        onMounted(() => this.poll());
        onWillUnmount(() => {
            this.stopped = true;
            clearInterval(this.clock);
            clearTimeout(this.timer);
        });
    }

    get title() {
        return _t("Reading the statement");
    }

    get message() {
        return this.state.status === "processing"
            ? _t("The AI service is reading the PDF…")
            : _t("Waiting for the reading to start…");
    }

    get elapsed() {
        const minutes = Math.floor(this.state.seconds / 60);
        const seconds = String(this.state.seconds % 60).padStart(2, "0");
        return `${minutes}:${seconds}`;
    }

    get stalled() {
        return this.state.status === "queued" && this.state.seconds >= STALLED_AFTER;
    }

    async poll() {
        if (this.stopped) {
            return;
        }
        const progress = await this.call("get_reading_progress");
        if (this.stopped || !progress) {
            return;
        }
        this.state.status = progress.reading_status;
        if (progress.finished) {
            this.stopped = true;
            const next = await this.call("action_after_reading", {
                origin: this.props.origin,
                wizard_id: this.props.wizardId || false,
            });
            this.props.handled.done = true;
            this.props.close();
            if (next) {
                await this.action.doAction(next);
            }
            return;
        }
        this.timer = setTimeout(() => this.poll(), POLL_INTERVAL);
    }

    async call(method, kwargs = {}) {
        try {
            return await this.orm.call("credit.card.statement", method, [[this.props.statementId]], kwargs);
        } catch (error) {
            this.stopped = true;
            this.props.handled.done = true;
            this.props.close();
            throw error;
        }
    }

    keepInBackground() {
        this.stopped = true;
        this.props.handled.done = true;
        this.props.close();
        openStatement(this.action, this.props);
    }
}

function openStatement(action, { statementId, origin }) {
    if (origin === "form") {
        return action.doAction({ type: "ir.actions.client", tag: "soft_reload" });
    }
    return action.doAction({
        type: "ir.actions.act_window",
        res_model: "credit.card.statement",
        res_id: statementId,
        views: [[false, "form"]],
        target: "current",
    });
}

async function statementReadingAction(env, action) {
    const params = action.params || {};
    const props = {
        statementId: params.statement_id,
        origin: params.origin || "form",
        wizardId: params.wizard_id || false,
        handled: { done: false },
    };
    if (props.origin === "wizard") {
        // Close the "New card statement" dialog that started the reading.
        await env.services.action.doAction({ type: "ir.actions.act_window_close" });
    }
    env.services.dialog.add(StatementReadingDialog, props, {
        // Closed with the X: same as "Continue in the background".
        onClose: () => {
            if (!props.handled.done) {
                props.handled.done = true;
                openStatement(env.services.action, props);
            }
        },
    });
}

registry.category("actions").add("credit_card_statement_reading", statementReadingAction);
