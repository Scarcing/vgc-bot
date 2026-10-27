import torch
from torch import nn


class Policy(nn.Module):
    """Compact recurrent candidate-order scorer; bootstrap encoding version 1."""
    def __init__(self, config):
        super().__init__()
        h = config['hidden']
        self.hidden = h
        self.observation = nn.Sequential(nn.Linear(config['observation_dim'], h), nn.Tanh())
        self.memory = nn.GRUCell(h, h)
        self.action = nn.Sequential(nn.Linear(config['action_dim'], h), nn.Tanh())
        self.score = nn.Sequential(nn.Linear(h * 3, h), nn.Tanh(), nn.Linear(h, 1))
        self.value = nn.Linear(h, 1)

    def forward(self, observation, actions, hidden):
        state = self.memory(self.observation(observation), hidden)
        action = self.action(actions)
        expanded = state.expand(action.shape[0], -1)
        logits = self.score(torch.cat([expanded, action, expanded * action], dim=-1)).squeeze(-1)
        return torch.distributions.Categorical(logits=logits.float()), self.value(state).squeeze(), state

    def forward_batch(self, observation, actions, hidden, mask):
        """Batched independent player views; masked padding is never a legal action."""
        state = self.memory(self.observation(observation), hidden)
        action = self.action(actions)
        expanded = state[:, None, :].expand_as(action)
        logits = self.score(torch.cat([expanded, action, expanded * action], dim=-1)).squeeze(-1)
        logits = logits.float().masked_fill(~mask, -torch.inf)
        return torch.distributions.Categorical(logits=logits), self.value(state).squeeze(-1), state
