// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title BaladiyaLedger
/// @notice Tranche releases for municipal public works + soulbound voter registry.
/// @dev Defence in depth: the Python policy gate already blocks a bad release, but
///      the contract re-checks the 20-point lag rule so a compromised or buggy agent
///      still cannot anchor an invalid release. Citizen identity never reaches the
///      chain: only salted residency commitments are stored.
contract BaladiyaLedger {
    uint16 public constant MAX_LAG_BP = 2000; // 20 percentage points, in basis points
    uint16 public constant FULL_BP = 10000; // 100 %
    uint8 public constant TOTAL_TRANCHES = 4;

    address public immutable owner;
    mapping(address => bool) public isAgent;

    struct TrancheRelease {
        bytes32 commitment;
        string projectCode;
        uint8 trancheIndex;
        uint256 amountMillimes;
        uint16 progressBp;
        uint16 paidBp;
        uint256 timestamp;
        address releasedBy;
    }

    mapping(bytes32 => TrancheRelease) public releases; // commitment => release
    mapping(bytes32 => uint8) private _released; // keccak256(projectCode) => count

    /// Soulbound registry: there is deliberately NO transfer function.
    mapping(bytes32 => string) public voterMunicipality;
    mapping(bytes32 => bool) public isVoter;

    event TrancheReleased(
        bytes32 indexed commitment,
        string projectCode,
        uint8 trancheIndex,
        uint256 amountMillimes,
        uint256 timestamp
    );
    event VoterRegistered(bytes32 indexed residencyCommitment, string municipality);
    event AgentUpdated(address indexed agent, bool allowed);

    modifier onlyOwner() {
        require(msg.sender == owner, "Only owner");
        _;
    }

    modifier onlyAgent() {
        require(isAgent[msg.sender], "Only agent");
        _;
    }

    constructor() {
        owner = msg.sender;
        isAgent[msg.sender] = true;
        emit AgentUpdated(msg.sender, true);
    }

    function setAgent(address agent, bool allowed) external onlyOwner {
        isAgent[agent] = allowed;
        emit AgentUpdated(agent, allowed);
    }

    function releasedTranches(string calldata projectCode) external view returns (uint8) {
        return _released[keccak256(bytes(projectCode))];
    }

    function releaseTranche(
        bytes32 commitment,
        string calldata projectCode,
        uint8 trancheIndex,
        uint256 amountMillimes,
        uint16 progressBp,
        uint16 paidBp
    ) external onlyAgent {
        require(progressBp <= FULL_BP && paidBp <= FULL_BP, "Percentage out of range");
        require(uint256(paidBp) <= uint256(progressBp) + MAX_LAG_BP, "Payment lag above 20 points");
        require(trancheIndex >= 1 && trancheIndex <= TOTAL_TRANCHES, "Invalid tranche index");
        require(amountMillimes > 0, "Amount must be positive");

        bytes32 key = keccak256(bytes(projectCode));
        require(trancheIndex == _released[key] + 1, "Tranche out of order");
        require(releases[commitment].timestamp == 0, "Commitment already used");

        releases[commitment] = TrancheRelease({
            commitment: commitment,
            projectCode: projectCode,
            trancheIndex: trancheIndex,
            amountMillimes: amountMillimes,
            progressBp: progressBp,
            paidBp: paidBp,
            timestamp: block.timestamp,
            releasedBy: msg.sender
        });
        _released[key] = trancheIndex;

        emit TrancheReleased(commitment, projectCode, trancheIndex, amountMillimes, block.timestamp);
    }

    function registerVoter(bytes32 residencyCommitment, string calldata municipality) external onlyAgent {
        require(!isVoter[residencyCommitment], "Voter already registered");
        isVoter[residencyCommitment] = true;
        voterMunicipality[residencyCommitment] = municipality;
        emit VoterRegistered(residencyCommitment, municipality);
    }
}
