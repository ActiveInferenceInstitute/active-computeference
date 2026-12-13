# Install and validate with the released wheel

Obtain the wheel and published `SHA256SUMS` from the software deposit. Compare the downloaded bytes against the wheel's specific checksum before installing in an isolated Python 3.13 or newer environment. Record the distribution checksum, version, and interpreter.

```sh
python -m pip install ./active_computeference-1.0.0-py3-none-any.whl
computeference --version
computeference --help
computeference validate models/examples/hmm.gnn.md
```

Follow the released README's working-directory guidance. Use a matching public fixture from the software archive if the CLI reports that the example path cannot be found. Record the validation result and the actual model source. The GNN source declares the parameters and topology. Its adjacent stack sidecar binds the source digest and supplies contracts. [Public README](https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/README.md) · [First model tutorial](https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/docs/tutorials/first-model.md)
