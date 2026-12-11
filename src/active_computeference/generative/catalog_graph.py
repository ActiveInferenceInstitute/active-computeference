"""Deterministic, descriptive probability and selected-scope graph projections.

Edges state source-declared relationships, never causal or qualification claims.
"""

from __future__ import annotations

from typing import Final

from pydantic import JsonValue

FAMILY_DEFINITIONS: Final = {
    "beta_bernoulli": {
        "parameter_prior": "theta ~ Beta(alpha,beta)",
        "observation_likelihood": "y_i | theta ~ Bernoulli(theta)",
        "joint": "Beta(theta;alpha,beta) product_{i in O} theta^y_i (1-theta)^(1-y_i)",
        "scope": "One declared binary event rate; O contains supplied observed trials only.",
    },
    "contextual_beta_bernoulli": {
        "parameter_prior": "theta_c ~ Beta(alpha_c,beta_c), independently under the declared research prior",
        "observation_likelihood": "y_i | c_i,theta ~ Bernoulli(theta_{c_i})",
        "joint": "product_c Beta(theta_c;alpha_c,beta_c) product_{i in O} theta_{c_i}^y_i (1-theta_{c_i})^(1-y_i)",
        "scope": "Conditional on the ordered declared context axis; no pooled rate or workload-independence inference.",
    },
    "gaussian_mean": {
        "parameter_prior": "mu ~ Normal(prior_mean,prior_variance)",
        "observation_likelihood": "y_i | mu ~ Normal(mu,observation_variance)",
        "joint": "Normal(mu;m0,v0) product_{i in O} Normal(y_i;mu,r)",
        "scope": "Known positive observation variance, scalar unknown mean; not selected by the current campaign.",
    },
    "categorical_hmm": {
        "parameter_prior": "z_0 ~ Categorical(initial); transition and emission are fixed declared parameters",
        "observation_likelihood": "y_t | z_t ~ Categorical(emission[z_t,:])",
        "joint": "initial[z_0] product_{t=1}^{T-1} transition[z_{t-1},z_t] product_{t in O} emission[z_t,y_t]",
        "scope": "First observation belongs to the initial state; no initial transition; not currently selected.",
    },
    "linear_gaussian_ssm": {
        "parameter_prior": "x_0 ~ Normal(initial_mean,initial_variance); F,H,Q,R are fixed declared parameters",
        "observation_likelihood": "y_t | x_t ~ Normal(H*x_t,R)",
        "transition_kernel": {
            "name": "K_Q",
            "positive_variance": {"condition": "Q>0", "distribution": "Normal", "mean": "F*x_prev", "variance": "Q"},
            "zero_variance": {"condition": "Q=0", "distribution": "Dirac", "location": "F*x_prev"},
        },
        "joint": "Normal(x_0;m0,v0) product_{t=1}^{T-1} K_Q(x_t|x_{t-1}) product_{t in O} Normal(y_t;H*x_t,R)",
        "scope": "Scalar state space with positive initial/observation variances and Q>=0. At Q=0 the transition is a deterministic Dirac point mass, not a zero-variance Normal density. First observation uses the initial state; not currently selected.",
    },
}
PLANNING_DEFINITION: Final = {
    "family": "discrete_pomdp",
    "scope": "Separate fixed action-indexed transition/emission/preference model for policy planning; not a sixth inference family.",
}
RELATIONS: Final = {
    "selects": ("layer", "selected-query"),
    "represented-by": ("layer", "representation"),
    "requires": ("layer", "capability"),
    "instantiates": ("selected-query", "family"),
    "has-parameter": ("selected-query", "parameter"),
    "observes": ("selected-query", "observable"),
    "parameterizes": ("parameter", "observable"),
    "has-obligation": ("composition-group", "composition"),
}
EDGE_SCOPE: Final = "Source-declared mapping; no causal effect, global joint posterior or qualification follows."


def build_graph(models: list[dict], compositions: dict[str, list[str]]) -> dict[str, JsonValue]:
    """Project exact admitted model parameters and selected-scope ownership edges."""
    nodes, edges = [], []

    def node(identity, kind, label, refs, **attributes):
        nodes.append({"id": identity, "type": kind, "label": label,
                      "source_refs": refs, "attributes": attributes})

    def edge(subject, relation, target, refs):
        edges.append({"id": f"{subject}|{relation}|{target}", "subject": subject,
                      "predicate": relation, "object": target, "source_refs": refs,
                      "status": "source-declared", "scope": EDGE_SCOPE})

    for family in FAMILY_DEFINITIONS:
        node("family:" + family, "family", family, ["src/active_computeference/generative/catalog_graph.py"], family_id=family,
             selected=any(row["family"] == family for row in models))
    for row in models:
        profile = row["profile_id"]
        layer, query = "layer:" + profile, "query:" + profile
        refs = [row["query"]["path"], row["sidecar"]["path"]]
        node(layer, "layer", row["name"], ["profiles/layers.json"], profile_id=profile,
             category=row["category"], qualified=False)
        node(query, "selected-query", row["observation"]["observable_id"], refs,
             profile_id=profile, family_id=row["family"], context_ids=row["context_ids"],
             parameter_count=row["parameter_count"], executable=True, fitted=False)
        projection = "projection:" + profile
        projection_refs = [row["normative_projection"][key]["path"] for key in ("query", "sidecar")]
        node(projection, "representation", "Normative " + profile, projection_refs,
             profile_id=profile, family_id="semantic_projection", executable=False)
        observable = "observable:" + profile
        node(observable, "observable", row["observation"]["observable_id"], refs,
             profile_id=profile, **row["observation"], native_contract=row["native_contract"])
        edge(layer, "selects", query, ["profiles/empirical_queries.json"])
        edge(layer, "represented-by", projection, projection_refs)
        edge(query, "instantiates", "family:" + row["family"], refs)
        edge(query, "observes", observable, refs)
        for index, prior in enumerate(row["priors"]):
            parameter = f"parameter:{profile}:{index}"
            node(parameter, "parameter", "theta" if prior["context_id"] is None else "theta[" + prior["context_id"] + "]",
                 refs, profile_id=profile, context_index=index, **prior,
                 distribution="Beta", normalized=True)
            edge(query, "has-parameter", parameter, refs)
            edge(parameter, "parameterizes", observable, refs)
        for capability in row["capabilities"]:
            identity = "capability:" + capability
            node(identity, "capability", capability, ["profiles/selected_capabilities.json"],
                 capability_id=capability, required=True, passed=None)
            edge(layer, "requires", identity, ["profiles/selected_capabilities.json"])
    for campaign, obligations in compositions.items():
        group = "composition-group:" + campaign
        node(group, "composition-group", campaign, ["profiles/selected_capabilities.json"], campaign=campaign)
        for obligation in obligations:
            identity = "composition:" + obligation
            node(identity, "composition", obligation, ["profiles/selected_capabilities.json"],
                 composition_id=obligation, required=True, passed=None)
            edge(group, "has-obligation", identity, ["profiles/selected_capabilities.json"])
    types = sorted({row["type"] for row in nodes})
    return {
        "node_types": [{"id": kind, "definition": "Source-defined " + kind + " in the selected catalog."} for kind in types],
        "relation_types": [{"id": name, "domain": [domain], "range": [target], "meaning": EDGE_SCOPE}
                           for name, (domain, target) in RELATIONS.items()],
        "nodes": sorted(nodes, key=lambda row: row["id"]),
        "edges": sorted(edges, key=lambda row: row["id"]),
    }
