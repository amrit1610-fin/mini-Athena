# Here we design the Portfolio structure that will take tickers and calculate it's price and risks per tick

from typing import List, Dict, Optional, Set
from .node import CalculationNode, Node


class PortfolioRiskNode(CalculationNode):
    """
    O(k) Incremental Aggregator: updates the portfolio total using only the
    subset of child position nodes that actually changed on the latest tick.
    """
    def __init__(self, name: str, position_nodes: List[Node]):
        super().__init__(name, lambda *args: 0.0, *position_nodes)
        self.position_nodes: List[Node] = list(position_nodes)
        self.last_values: Dict[Node, float] = {}
        self.dirty_children: Set[Node] = set(position_nodes)
        self.running_total: float = 0.0

    def mark_dirty(self, source: Optional[Node] = None) -> None:
        # Always record the dirty child, even if this portfolio node is already dirty
        if source is not None:
            self.dirty_children.add(source)
        else:
            self.dirty_children.update(self.position_nodes)

        if not self.is_dirty:
            self.is_dirty = True
            for obs in self.observers:
                obs.mark_dirty(self)

    def add_position(self, node: Node) -> None:
        if node not in self.position_nodes:
            self.position_nodes.append(node)
            self.dependencies = tuple(self.position_nodes)
            node.add_observer(self)
            self.mark_dirty(node)

    def get_value(self) -> float:
        if self.is_dirty:
            for child in self.dirty_children:
                old_val = self.last_values.get(child, 0.0)
                new_val = child.get_value()
                self.running_total += (new_val - old_val)
                self.last_values[child] = new_val

            self.dirty_children.clear()
            self.value = self.running_total
            self.eval_count += 1
            self.is_dirty = False
        return self.value

    def get_risk_summary(self) -> Dict[str, float]:
        return {
            "portfolio_name": self.name,
            "total_value": self.get_value(),
            "position_count": len(self.position_nodes),
        }


class PortfolioBook:
    """
    Manages the six independent treetop PortfolioRiskNodes (NPV + 5 Greeks)
    so incompatible financial units are never mixed.
    """
    def __init__(self, name: str):
        self.name = name
        self.positions = []

        self.npv_node   = PortfolioRiskNode(f"{name}_NPV",   [])
        self.delta_node = PortfolioRiskNode(f"{name}_Delta", [])
        self.gamma_node = PortfolioRiskNode(f"{name}_Gamma", [])
        self.vega_node  = PortfolioRiskNode(f"{name}_Vega",  [])
        self.theta_node = PortfolioRiskNode(f"{name}_Theta", [])
        self.rho_node   = PortfolioRiskNode(f"{name}_Rho",   [])

    def add_option(self, option) -> None:
        """Wires an option's extractor nodes into the portfolio's risk treetops."""
        self.positions.append(option)
        self.npv_node.add_position(option.price_node)
        self.delta_node.add_position(option.delta_node)
        self.gamma_node.add_position(option.gamma_node)
        self.vega_node.add_position(option.vega_node)
        self.theta_node.add_position(option.theta_node)
        self.rho_node.add_position(option.rho_node)

    def get_snapshot(self) -> Dict[str, float]:
        """Lazily evaluates only dirty branches and returns full portfolio risk."""
        return {
            "NPV":   self.npv_node.get_value(),
            "Delta": self.delta_node.get_value(),
            "Gamma": self.gamma_node.get_value(),
            "Vega":  self.vega_node.get_value(),
            "Theta": self.theta_node.get_value(),
            "Rho":   self.rho_node.get_value(),
        }