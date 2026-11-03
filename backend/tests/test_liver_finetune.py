import numpy as np

from scripts.finetune_liver import sample_patch, validation_acceptance, configure_trainable, confirmation_acceptance


def test_training_patch_keeps_image_label_alignment_with_flips_and_padding():
    image = np.zeros((1, 5, 7, 9), np.float32)
    target = np.zeros((1, 5, 7, 9), np.int16)
    image[0, 0, 1, 8] = 7
    target[0, 0, 1, 8] = 1
    foreground = np.array([[0, 1, 8]])
    copies = image.copy(), target.copy()
    for seed in range(12):
        x, y = sample_patch(image, target, foreground, np.random.default_rng(seed), patch=(8, 8, 8))
        assert x.shape == (1, 8, 8, 8) and y.shape == (8, 8, 8)
        np.testing.assert_array_equal(x[0] > 0, y > 0)
    np.testing.assert_array_equal(image, copies[0])
    np.testing.assert_array_equal(target, copies[1])


def test_acceptance_requires_both_validation_cases_and_absolute_quality_floor():
    assert validation_acceptance([.6, .6], [.7, .7])
    assert not validation_acceptance([.8, .6], [.79, .8])
    assert not validation_acceptance([.1, .1], [.4, .4])
    assert not validation_acceptance([.6, .6], [.61, .61])
    assert not validation_acceptance([.6, .6], [.9, None])
    assert not validation_acceptance([.6, .6], [.9])


def test_decoder_freezing_excludes_shared_encoder_reference_from_optimizer():
    import torch
    from torch import nn
    network = nn.Module()
    network.encoder = nn.Linear(2, 2)
    network.decoder = nn.Module()
    network.decoder.encoder = network.encoder  # Dynamic architectures may share this reference.
    network.decoder.head = nn.Linear(2, 2)
    parameters = configure_trainable(network, decoder_only=True)
    assert all(not p.requires_grad for p in network.encoder.parameters())
    assert all(p.requires_grad for p in network.decoder.head.parameters())
    assert {id(p) for p in parameters} == {id(p) for p in network.decoder.head.parameters()}


def test_confirmation_does_not_allow_mean_gain_to_hide_new_case_regression():
    assert confirmation_acceptance([.55, .6], [.6, .7])
    assert not confirmation_acceptance([.55, .6], [.9, .59])
    assert not confirmation_acceptance([.1, .1], [.4, .4])
    assert not confirmation_acceptance([.55, .6], [.9, None])


def test_probability_ensemble_preserves_grid_and_rejects_corrupt_source_before_averaging():
    import pytest
    from scripts.ensemble_tuned_liver import mean_probabilities
    foreground = np.full((2, 3, 4), .2, np.float32)
    a = np.stack([1-foreground, foreground])
    b = a[::-1].copy()
    result = mean_probabilities([a, b])
    np.testing.assert_allclose(result, .5)
    assert result.shape == a.shape
    with pytest.raises(ValueError):
        mean_probabilities([a, b[:, :, :, :2]])
    bad = a.copy()
    bad[0, 0, 0, 0] = 1.2
    with pytest.raises(ValueError):
        mean_probabilities([a, bad])


def test_small_lesion_patient_sampling_retains_negative_patients_and_uses_only_supplied_counts():
    import pytest
    from scripts.finetune_liver import patient_sampling_weights
    weights = patient_sampling_weights([0, 100, 10000])
    assert weights[0] > 0 and weights[1] > weights[2] > weights[0]
    assert np.isclose(weights.sum(), 1)
    np.testing.assert_allclose(patient_sampling_weights([0, 0]), [.5, .5])
    for counts in ([], [0, -1], [1, np.nan]):
        with pytest.raises(ValueError):
            patient_sampling_weights(counts)
