// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import {Test} from "forge-std/Test.sol";
import {BaladiyaLedger} from "../BaladiyaLedger.sol";

contract BaladiyaLedgerTest is Test {
    BaladiyaLedger ledger;
    address stranger = address(0xBEEF);
    bytes32 constant C1 = keccak256("c1");
    bytes32 constant C2 = keccak256("c2");

    function setUp() public {
        ledger = new BaladiyaLedger();
    }

    function test_nominalRelease() public {
        ledger.releaseTranche(C1, "SIM-0001", 1, 25_000_000, 5000, 4000);
        assertEq(ledger.releasedTranches("SIM-0001"), 1);
        (bytes32 c,, uint8 idx, uint256 amount,,,,) = ledger.releases(C1);
        assertEq(c, C1);
        assertEq(idx, 1);
        assertEq(amount, 25_000_000);
    }

    function test_exactlyTwentyPointLagIsAccepted() public {
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 3000, 5000);
        assertEq(ledger.releasedTranches("SIM-0001"), 1);
    }

    function test_lagOfTwentyFivePointsIsRejected() public {
        vm.expectRevert(bytes("Payment lag above 20 points"));
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 3000, 5500);
    }

    function test_trancheOutOfOrderIsRejected() public {
        vm.expectRevert(bytes("Tranche out of order"));
        ledger.releaseTranche(C1, "SIM-0001", 2, 1, 5000, 5000);
    }

    function test_sequentialTranchesPerProject() public {
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 5000, 5000);
        ledger.releaseTranche(C2, "SIM-0001", 2, 1, 6000, 6000);
        assertEq(ledger.releasedTranches("SIM-0001"), 2);
        assertEq(ledger.releasedTranches("SIM-0002"), 0);
    }

    function test_fifthTrancheIsRejected() public {
        vm.expectRevert(bytes("Invalid tranche index"));
        ledger.releaseTranche(C1, "SIM-0001", 5, 1, 5000, 5000);
    }

    function test_duplicateCommitmentIsRejected() public {
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 5000, 5000);
        vm.expectRevert(bytes("Commitment already used"));
        ledger.releaseTranche(C1, "SIM-0002", 1, 1, 5000, 5000);
    }

    function test_onlyAgentCanRelease() public {
        vm.prank(stranger);
        vm.expectRevert(bytes("Only agent"));
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 5000, 5000);
    }

    function test_ownerCanAuthorizeAnAgent() public {
        ledger.setAgent(stranger, true);
        vm.prank(stranger);
        ledger.releaseTranche(C1, "SIM-0001", 1, 1, 5000, 5000);
        assertEq(ledger.releasedTranches("SIM-0001"), 1);
    }

    function test_strangerCannotAuthorizeAgents() public {
        vm.prank(stranger);
        vm.expectRevert(bytes("Only owner"));
        ledger.setAgent(stranger, true);
    }

    function test_voterRegisteredOnceOnly() public {
        ledger.registerVoter(C1, "Kasserine");
        assertTrue(ledger.isVoter(C1));
        assertEq(ledger.voterMunicipality(C1), "Kasserine");
        vm.expectRevert(bytes("Voter already registered"));
        ledger.registerVoter(C1, "Kasserine");
    }
}
